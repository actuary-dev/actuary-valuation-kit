"""Policy comparisons reconcile the complete selected path, including unmatched rows."""

import json
import math
import shutil
from pathlib import Path

import polars as pl
import pytest

from avk import api
from avk.demo.generate import generate
from avk.ui.studio import movers
from avk.ui.studio.movers import by_policy, compare, heaviest

pytestmark = pytest.mark.ui
AMOUNT = "MCEV_BEL_BE"


def test_biggest_move_after_row_20000_and_new_business_drive_full_book(tmp_path: Path) -> None:
    a = tmp_path / "a.parquet"
    b = tmp_path / "b.parquet"
    ids = [f"P{i:05}" for i in range(20_001)]
    pl.DataFrame({"Policy_Number": [*ids, "Exit"], AMOUNT: [1.0] * 20_001 + [30.0]}).write_parquet(
        a
    )
    pl.DataFrame(
        {"Policy_Number": [*ids, "Entry"], AMOUNT: [1.0] * 20_000 + [101.0, 50.0]}
    ).write_parquet(b)
    result = compare(a, b, AMOUNT, additive=True)
    assert result["scenario"] is None and result["scenarios"] == []
    assert result["matched"] == 20_001
    assert result["only_a"] == result["only_b"] == 1
    assert result["missing_a"] == result["missing_b"] == 0
    assert result["total_a"] == 20_031
    assert result["total_b"] == 20_151
    assert result["bridge"] == {"matched": 100, "entered": 50, "exited": -30}
    assert len(result["rows"]) == 25
    assert result["rows"][:3] == [
        {"id": "P20000", "a": 1, "b": 101, "diff": 100, "status": "matched"},
        {"id": "Entry", "a": None, "b": 50, "diff": 50, "status": "only_b"},
        {"id": "Exit", "a": 30, "b": None, "diff": -30, "status": "only_a"},
    ]
    assert result["rows"][3]["id"] == "P00000"


def test_reordered_csv_paths_keep_exact_policy_and_scenario_keys(tmp_path: Path) -> None:
    a = tmp_path / "a.csv"
    b = tmp_path / "b.csv"
    header = f"Scenario,Policy_Number,{AMOUNT}\n"
    a.write_text(header + "1,1,1000\n01,00001,10\n01,1,15\n2,1,888\n", encoding="utf-8")
    b.write_text(header + "01,1,12\n01,00001,20\n1,1,990\n3,1,999\n", encoding="utf-8")
    result = compare(a, b, AMOUNT, additive=True)
    assert result["scenarios"] == ["01", "1"]
    assert result["scenario"] == "01"
    assert result["paths_only_a"] == result["paths_only_b"] == 1
    assert result["total_a"] == 25 and result["total_b"] == 32
    assert result["rows"] == [
        {"id": "00001", "a": 10, "b": 20, "diff": 10, "status": "matched"},
        {"id": "1", "a": 15, "b": 12, "diff": -3, "status": "matched"},
    ]
    assert compare(a, b, AMOUNT, "1", additive=True)["rows"][0]["diff"] == -10
    with pytest.raises(ValueError, match="scenario"):
        compare(a, b, AMOUNT, "2", additive=True)


def test_missing_measurements_are_not_zero_or_absent_policies(tmp_path: Path) -> None:
    a = tmp_path / "a.parquet"
    b = tmp_path / "b.parquet"
    ids = ["Zero", "Missing", "NaN", "Infinite"]
    pl.DataFrame(
        {"Policy_Number": ids, AMOUNT: [0.0, None, float("nan"), float("inf")]}
    ).write_parquet(a)
    pl.DataFrame({"Policy_Number": ids, AMOUNT: [7, 1, 2, 3]}).write_parquet(b)
    result = compare(a, b, AMOUNT, additive=True)
    assert result["matched"] == 4
    assert result["missing_a"] == 3 and result["missing_b"] == 0
    assert result["total_a"] is None and result["total_b"] == 13
    assert result["bridge"] is None
    assert result["rows"][0] == {"id": "Zero", "a": 0, "b": 7, "diff": 7, "status": "matched"}
    assert all(r["a"] is None and r["diff"] is None for r in result["rows"][1:])


def test_non_summable_measures_have_no_book_sum_or_entry_delta(tmp_path: Path) -> None:
    a = tmp_path / "a.parquet"
    b = tmp_path / "b.parquet"
    column = "CASHFLOWS_NET_RESERVE_PP_RESERVING"
    pl.DataFrame({"Policy_Number": ["P"], column: [8.0]}).write_parquet(a)
    pl.DataFrame({"Policy_Number": ["P", "Q"], column: [7.0, 10.0]}).write_parquet(b)
    result = compare(a, b, column, additive=False)
    assert not result["additive"]
    assert result["bridge"] is None
    assert result["total_a"] is result["total_b"] is None
    assert result["rows"] == [
        {"id": "P", "a": 8, "b": 7, "diff": -1, "status": "matched"},
        {"id": "Q", "a": None, "b": 10, "diff": None, "status": "only_b"},
    ]


@pytest.mark.parametrize("bad_id", [None, " ", "secret"])
def test_invalid_or_duplicate_policy_ids_stop_comparison(
    tmp_path: Path, bad_id: str | None
) -> None:
    a = tmp_path / "a.parquet"
    b = tmp_path / "b.parquet"
    pl.DataFrame({"Policy_Number": ["secret"], AMOUNT: [4]}).write_parquet(a)
    pl.DataFrame({"Policy_Number": ["secret", bad_id], AMOUNT: [5, 6]}).write_parquet(b)
    with pytest.raises(ValueError, match="policy") as exc:
        compare(a, b, AMOUNT, additive=True)
    assert "secret" not in str(exc.value)


def test_rejects_incompatible_path_sets_and_invalid_measures(tmp_path: Path) -> None:
    a = tmp_path / "a.parquet"
    b = tmp_path / "b.parquet"
    frame = pl.DataFrame({"Policy_Number": ["P"], AMOUNT: [1], "label": ["x"]})
    frame.write_parquet(a)
    for column in ("Policy_Number", "missing", "label", "*"):
        with pytest.raises(ValueError):
            compare(a, a, column, additive=True)
    with pytest.raises(ValueError, match="scenario"):
        compare(a, a, AMOUNT, "Central", additive=True)
    frame.with_columns(Scenario=pl.lit("Central")).write_parquet(b)
    with pytest.raises(ValueError, match="scenario"):
        compare(a, b, AMOUNT, additive=True)
    for scenario in (" ", "Down"):
        frame.with_columns(Scenario=pl.lit(scenario)).write_parquet(a)
        with pytest.raises(ValueError, match="scenario"):
            compare(a, b, AMOUNT, additive=True)


def test_reordering_offsetting_amounts_cannot_create_a_portfolio_move(tmp_path: Path) -> None:
    a = tmp_path / "a.parquet"
    b = tmp_path / "b.parquet"
    frame = pl.DataFrame({"Policy_Number": ["L", "S", "M"], AMOUNT: [1e16, 1.0, -1e16]})
    frame.write_parquet(a)
    frame.sort("Policy_Number").write_parquet(b)
    result = compare(a, b, AMOUNT, additive=True)
    assert result["total_a"] == result["total_b"] == 1.0


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ([1e308], [-1e308]),
        ([1e308, 1e308], [0.0, 0.0]),
        ([5e307, 5e307], [-5e307, -5e307]),
    ],
)
def test_nonfinite_output_cannot_reach_browser(
    tmp_path: Path, left: list[float], right: list[float]
) -> None:
    a = tmp_path / "a.parquet"
    b = tmp_path / "b.parquet"
    ids = ["A", "B"][: len(left)]
    pl.DataFrame({"Policy_Number": ids, AMOUNT: left}).write_parquet(a)
    pl.DataFrame({"Policy_Number": ids, AMOUNT: right}).write_parquet(b)
    with pytest.raises(ValueError, match="overflow"):
        compare(a, b, AMOUNT, additive=True)


def test_policy_values_at_the_headline_step_add_up_to_the_published_figure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    book = generate(tmp_path / "book", "TERM", 6, 3)
    settings = json.loads(book.with_name("cases.json").read_text(encoding="utf-8"))
    run = tmp_path / "run"
    run.mkdir()
    settings["Output_path"] = str(run / "output")
    (run / "run.json").write_text(json.dumps(settings), encoding="utf-8")
    api.run(run / "run.json")
    case = settings["Cases"][0]["Name"]
    outputs = {
        "Base": run / "output" / "TERM_Base_seriatim_output.csv",
        case: run / "output" / case / f"TERM_{case}_seriatim_output.csv",
    }
    for name, output in outputs.items():
        kept = by_policy(run, "TERM", None if name == "Base" else name, AMOUNT, 1)
        assert kept.is_relative_to(run / "by_policy")
        published = pl.read_csv(output.with_name(f"TERM_{name}_aggregate_output.csv"))
        at_one = published.filter(pl.col("Projection_Step") == 1)[AMOUNT].item()
        assert math.isclose(pl.read_parquet(kept)[AMOUNT].sum(), at_one, rel_tol=1e-12)
        assert pl.read_csv(output)[AMOUNT].sum() != pytest.approx(at_one)
        top = heaviest(kept, AMOUNT, 2)
        assert top["policies"] == 6 and len(top["rows"]) == 2
        assert math.isclose(
            top["other"] + sum(row["value"] for row in top["rows"]), at_one, rel_tol=1e-12
        )
    with pytest.raises(ValueError, match="per policy or a ratio"):
        by_policy(run, "TERM", None, "CASHFLOWS_GROSS_RESERVE_PP_RESERVING", 1)
    monkeypatch.setattr(movers, "MOST_POLICIES", 5)
    with pytest.raises(ValueError, match="more than 5 policies"):
        by_policy(run, "TERM", None, AMOUNT, 2)
    monkeypatch.undo()
    # Inputs that changed since the run no longer give its figure, so nothing is shown for them.
    shutil.rmtree(run / "by_policy")
    policies = book.with_name("policies.csv")
    policies.write_text("\n".join(policies.read_text().splitlines()[:-1]) + "\n")
    with pytest.raises(ValueError, match="no longer add up"):
        by_policy(run, "TERM", None, AMOUNT, 1)
    assert not list(run.glob("by_policy/*"))
