"""Every public measure is explicitly classified, and totals follow the classification.

The output dictionary reads most kinds from formulas. The measure register declares the
rest: every seriatim column the product does not declare as a ratio, and every column the
formula reading would leave to its default. These tests keep that true as products change,
and check that the policy comparison, the operator comparison and the trace share one rule
for adding policy values.
"""

from pathlib import Path

import polars as pl
import pytest

from avk.api import output_dictionary
from avk.runs.operator.kinds import (
    AGGREGATION,
    ATTRIBUTE,
    CONTRACT,
    KINDS,
    PER_POLICY,
    PRESENT_VALUE,
    SUMMABLE,
    summable,
)
from avk.runs.operator.measures import AGGREGATE, PROPOSED, REGISTER, REVIEWED, SERIATIM


@pytest.fixture(scope="module")
def dictionary() -> pl.DataFrame:
    return output_dictionary()


def _table(row: dict[str, object]) -> str:
    return SERIATIM if row["Table"] == "seriatim" else AGGREGATE


def test_no_public_measure_is_classified_by_the_default_rule(dictionary):
    guessed = dictionary.filter(pl.col("Evidence").str.starts_with("default"))
    assert guessed.select("Product", "Table", "Output").to_dicts() == []


def test_every_seriatim_column_is_declared(dictionary):
    seriatim = dictionary.filter(pl.col("Table") == "seriatim")
    undeclared = seriatim.filter(
        ~pl.col("Evidence").str.starts_with("register")
        & ~pl.col("Evidence").str.starts_with("declared")
    )
    assert undeclared.select("Product", "Output").to_dicts() == []


def test_register_entries_name_existing_columns_and_known_kinds(dictionary):
    present = {
        (str(row["Product"]), _table(row), str(row["Output"]))
        for row in dictionary.iter_rows(named=True)
    }
    assert sorted(set(REGISTER) - present) == []
    for key, declared in REGISTER.items():
        assert declared.kind in KINDS, key
        assert declared.status in (PROPOSED, REVIEWED), key
        assert declared.note and declared.units, key


def test_register_decides_kind_units_sign_and_evidence(dictionary):
    found = {
        (str(row["Product"]), _table(row), str(row["Output"])): row
        for row in dictionary.iter_rows(named=True)
    }
    for key, declared in REGISTER.items():
        row = found[key]
        assert row["Kind"] == declared.kind, key
        assert row["Units"] == declared.units, key
        assert row["Evidence"] == f"register ({declared.status}): {declared.note}", key
        assert row["Aggregation"].startswith(AGGREGATION[declared.kind]), key
        if declared.sign is not None:
            assert row["Sign"] == declared.sign, key


def test_summable_follows_the_kind(dictionary):
    for row in dictionary.iter_rows(named=True):
        assert row["Summable"] is summable(str(row["Kind"])), (row["Product"], row["Output"])
    assert SUMMABLE == {"flow", "opening stock", "closing stock", "present value", CONTRACT}


def test_term_policy_totals_are_unchanged_and_ratios_excluded(dictionary):
    term = dictionary.filter((pl.col("Product") == "TERM") & (pl.col("Table") == "seriatim"))
    totals = term.filter(pl.col("Summable"))["Output"].to_list()
    assert totals == [
        "MCEV_pvfp_BE",
        "MCEV_pv_premium_BE",
        "MCEV_bel_BE",
        "MCEV_fcc_BE",
        "Annualised_premium",
    ]
    reserve = term.filter(pl.col("Output") == "cashflows_net_reserve_pp_reserving")
    assert reserve.row(0, named=True)["Kind"] == PER_POLICY
    assert not reserve.row(0, named=True)["Summable"]


@pytest.mark.parametrize(
    ("product", "table", "output", "kind"),
    [
        # Codes, time indices and factors read as flows of currency before the register.
        ("DEFERRED_ANNUITY", "seriatim", "Vesting_Month", ATTRIBUTE),
        ("DEFERRED_ANNUITY", "seriatim", "Annuity_Factor", ATTRIBUTE),
        ("PARTICIPATING", "seriatim", "reserve_floor_code", ATTRIBUTE),
        ("PARTICIPATING", "seriatim", "time_maturity", ATTRIBUTE),
        ("PARTICIPATING", "aggregate, policy-month", "time_maturity", ATTRIBUTE),
        ("PARTICIPATING", "seriatim", "payout_ratio", ATTRIBUTE),
        # A reserve per life read as a present value of the whole policy.
        ("NONPAR_SAVINGS", "seriatim", "cashflows_opening_reserve_pp_BE", PER_POLICY),
        # An opening account of the lives in force read as a monthly flow.
        ("UNIVERSAL_LIFE", "aggregate, policy-month", "ledger_account_begin_in_force_BE", None),
        # A market-consistent liability read as a monthly flow.
        ("UNIT_LINKED", "seriatim", "MCEV_bel_MC", PRESENT_VALUE),
        ("PARTICIPATING", "seriatim", "sum_assured", CONTRACT),
    ],
)
def test_previously_misread_columns(dictionary, product, table, output, kind):
    row = dictionary.filter(
        (pl.col("Product") == product) & (pl.col("Table") == table) & (pl.col("Output") == output)
    ).row(0, named=True)
    assert row["Kind"] == (kind or "opening stock")
    assert row["Evidence"].startswith("register")


def test_attribute_rows_are_flagged_in_operator_comparisons():
    from avk.runs.operator.compare import compare_frames

    frame = pl.DataFrame({"Projection_Step": [0, 1], "time_maturity": [0.0, 3.0]})
    dictionary = {("PARTICIPATING", "time_maturity"): {"Kind": ATTRIBUTE, "Units": "indicator"}}
    rows, _warnings = compare_frames(
        {"PARTICIPATING": frame},
        {"PARTICIPATING": frame.with_columns(pl.col("time_maturity") + 1)},
        step=1,
        dictionary=dictionary,
    )
    row = rows.filter(pl.col("Measure") == "time_maturity").row(0, named=True)
    assert "policy attribute: not additive" in row["Status"]


def _two_runs(tmp_path: Path, product: str, frames: tuple[pl.DataFrame, pl.DataFrame]) -> str:
    from avk.ui.studio.store import RunMeta, Store, now

    store = Store(tmp_path)
    filename = f"{product}_seriatim_output.parquet"
    for run, frame in zip(("a", "b"), frames, strict=True):
        store.save_meta(
            RunMeta(
                run,
                run,
                "book",
                "run.json",
                now(),
                "Valuation",
                [product],
                "2025-12-31",
                status="completed",
            )
        )
        output = store.run_dir(run) / "output"
        output.mkdir()
        frame.write_parquet(output / filename)
    return filename


@pytest.mark.ui
def test_studio_totals_follow_the_dictionary(tmp_path: Path) -> None:
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from avk.ui.studio.server import create_app

    left = pl.DataFrame(
        {
            "Policy_Number": ["P1", "P2"],
            "MCEV_bel_BE": [100.0, 50.0],
            "cashflows_net_reserve_pp_reserving": [8.0, 9.0],
            "unclassified": [1.0, 2.0],
        }
    )
    right = pl.DataFrame(
        {
            "Policy_Number": ["P1", "P3"],
            "MCEV_bel_BE": [110.0, 40.0],
            "cashflows_net_reserve_pp_reserving": [7.0, 6.0],
            "unclassified": [3.0, 4.0],
        }
    )
    filename = _two_runs(tmp_path, "TERM", (left, right))
    with TestClient(create_app(tmp_path)) as client:
        url = "/api/runs/a/movers"
        query = {"other": "b", "path": filename}

        value = client.get(url, params=query | {"column": "MCEV_bel_BE"}).json()
        assert value["additive"] is True
        assert value["measure"]["kind"] == PRESENT_VALUE
        assert value["measure"]["evidence"].startswith("register")
        assert (value["total_a"], value["total_b"]) == (150.0, 150.0)
        assert value["bridge"] == {"matched": 10.0, "entered": 40.0, "exited": -50.0}

        ratio = client.get(url, params=query | {"column": "cashflows_net_reserve_pp_reserving"})
        ratio_report = ratio.json()
        assert ratio_report["additive"] is False
        assert ratio_report["measure"]["kind"] == PER_POLICY
        assert ratio_report["total_a"] is ratio_report["total_b"] is None

        unknown = client.get(url, params=query | {"column": "unclassified"}).json()
        assert unknown["additive"] is False and unknown["measure"] is None
        assert unknown["bridge"] is None


@pytest.mark.ui
def test_studio_never_totals_participating_codes(tmp_path: Path) -> None:
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from avk.ui.studio.server import create_app

    frame = pl.DataFrame({"Policy_Number": ["P1", "P2"], "reserve_floor_code": [1.0, 2.0]})
    filename = _two_runs(tmp_path, "PARTICIPATING", (frame, frame))
    with TestClient(create_app(tmp_path)) as client:
        query = {"other": "b", "path": filename, "column": "reserve_floor_code"}
        report = client.get("/api/runs/a/movers", params=query).json()
    assert report["additive"] is False
    assert report["measure"]["kind"] == ATTRIBUTE
    assert report["total_a"] is None
