"""Studio reports on synthetic completed runs, including records beyond the visible page."""

from pathlib import Path
from typing import Any

import polars as pl
import pytest

from avk.ui.studio import results

pytestmark = pytest.mark.ui


@pytest.mark.parametrize("key", ["Policy Number", "Policy ID", "Policy_Number"])
def test_numeric_looking_identifiers_survive_search_filter_and_series(
    tmp_path: Path, key: str
) -> None:
    path = tmp_path / "TERM_seriatim_output.csv"
    path.write_text(
        f"{key},Scenario,amount\n00001,00,11\n1,0,12\n02,01,13\n9007199254740993,03,14\n"
    )
    page = results.read_output(path, filters=[(key, "00001")])
    assert page["rows"] == [["00001", "00", 11]]
    assert page["dtypes"] == {key: "text", "Scenario": "text", "AMOUNT": "int"}
    assert results.read_output(path, search="00001")["total"] == 1
    assert results.column_values(path, [key, "Scenario"]) == {
        key: ["00001", "1", "02", "9007199254740993"],
        "Scenario": ["00", "0", "01", "03"],
    }


@pytest.mark.parametrize("suffix", [".csv", ".parquet"])
def test_ifrs_totals_include_last_group_and_respect_filter(tmp_path: Path, suffix: str) -> None:
    path = tmp_path / ("IFRS17_rollforward" + suffix)
    frame = pl.DataFrame(
        {
            "portfolio": ["01"] * 500 + ["1"],
            "cohort": range(501),
            "csm_release": [-1] * 500 + [-9000],
            "csm_closing": [0.0] * 500 + [None],
            "release_fraction": [0.5] * 501,
        }
    )
    if suffix == ".csv":
        frame.write_csv(path)
    else:
        frame.write_parquet(path)
    page = results.read_output(path, limit=500)
    assert page["total"] == 501 and len(page["rows"]) == 500
    assert page["totals"] == {
        "CSM_RELEASE": {"value": -9500, "missing": 0},
        "CSM_CLOSING": {"value": None, "missing": 1},
    }
    filtered = results.read_output(
        path, offset=2, limit=1, sort="cohort", descending=True, filters=[("portfolio", "01")]
    )
    assert filtered["rows"][0][:2] == ["01", 497]
    assert filtered["total"] == 500
    assert filtered["totals"]["CSM_RELEASE"] == {"value": -500, "missing": 0}
    assert filtered["totals"]["CSM_CLOSING"] == {"value": 0, "missing": 0}
    empty = results.read_output(path, search="absent")
    assert empty["total"] == 0 and empty["totals"]["CSM_RELEASE"]["value"] is None


def test_boolean_group_values_are_missing(tmp_path: Path) -> None:
    path = tmp_path / "TERM_IFRS17_group_output.csv"
    path.write_text("portfolio,bel_current\nA,true\nB,false\n")
    page = results.read_output(path)
    assert page["totals"]["BEL_CURRENT"] == {"value": None, "missing": 2}
    assert page["rows"] == [["A", None], ["B", None]]


def test_signed_group_totals_do_not_lose_small_offsetting_amounts(tmp_path: Path) -> None:
    path = tmp_path / "IFRS17_rollforward.csv"
    path.write_text("portfolio,csm_assumptions\nA,1e16\nB,1\nC,-1e16\n")
    assert results.read_output(path)["totals"]["CSM_ASSUMPTIONS"]["value"] == 1


def test_group_totals_distinguish_nonfinite_invalid_and_zero(tmp_path: Path) -> None:
    path = tmp_path / "TERM_IFRS17_group_output.csv"
    path.write_text(
        "portfolio,policies,bel_current,ra_current,loss_component\n"
        "NA,1,NaN,0,3\nX,2,inf,0,unknown\nY,3,,0,4\n"
    )
    page = results.read_output(path, limit=1)
    assert page["totals"] == {
        "POLICIES": {"value": 6, "missing": 0},
        "BEL_CURRENT": {"value": None, "missing": 3},
        "RA_CURRENT": {"value": 0, "missing": 0},
        "LOSS_COMPONENT": {"value": None, "missing": 1},
    }
    assert page["rows"][0] == ["NA", 1, None, 0, 3]
    assert "totals" not in results.page(pl.DataFrame({"policies": [2]}))


def test_projection_uses_exact_path_and_lists_all_paths_before_paging(tmp_path: Path) -> None:
    path = tmp_path / "TERM_Base_aggregate_output.csv"
    path.write_text("Scenario,Projection_Step,MCEV_BEL_BE\n1,1,20\n01,0,10\n01,1,11\n")
    assert results.read_output(path, limit=1)["scenarios"] == ["01", "1"]
    data = results.column_values(path, ["Projection_Step", "MCEV_BEL_BE"], scenario="01")
    assert data == {"Projection_Step": [0, 1], "MCEV_BEL_BE": [10, 11]}


@pytest.mark.parametrize("kind", ["csv", "parquet"])
def test_a_result_written_before_the_names_were_in_capitals_still_opens(
    tmp_path: Path, kind: str
) -> None:
    path = tmp_path / f"TERM_Base_aggregate_output.{kind}"
    frame = pl.DataFrame({"Projection_Step": [0, 1], "MCEV_bel_BE": [20.0, 21.0]})
    if kind == "csv":
        frame.write_csv(path)
    else:
        frame.write_parquet(path)
    page = results.read_output(path)
    assert page["columns"] == ["Projection_Step", "MCEV_BEL_BE"]
    assert results.column_values(path, ["MCEV_BEL_BE"]) == {"MCEV_BEL_BE": [20.0, 21.0]}


def test_api_compares_only_completed_seriatim_and_serves_full_totals(tmp_path: Path) -> None:
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from avk.ui.studio.server import create_app
    from avk.ui.studio.store import RunMeta, Store, now

    store = Store(tmp_path)
    filename = "TERM_seriatim_output.csv"
    for run, amount in (("a", 10), ("b", 15)):
        store.save_meta(
            RunMeta(
                run,
                run,
                "term",
                "run.json",
                now(),
                "Valuation",
                ["TERM"],
                "2025-12-31",
                status="completed",
            )
        )
        output = store.run_dir(run) / "output"
        output.mkdir()
        (output / filename).write_text(f"Policy_Number,MCEV_PVFP_BE\n001,{amount}\n")
        (output / "IFRS17_rollforward.csv").write_text("portfolio,csm_release\nX,-2\nY,-7\n")
    with TestClient(create_app(tmp_path)) as client:
        params = {"path": "IFRS17_rollforward.csv", "limit": 1}
        page = client.get("/api/runs/a/output", params=params).json()
        assert page["totals"]["CSM_RELEASE"] == {"value": -9, "missing": 0}
        assert len(page["rows"]) == 1
        url = "/api/runs/a/movers"
        query = {"other": "b", "path": filename, "column": "MCEV_PVFP_BE"}
        report = client.get(url, params=query).json()
        assert report["step"] == 0 and report["headline_step"] == 1
        assert report["rows"][0]["id"] == "001"
        assert report["rows"][0]["diff"] == 5
        # Two cases of one run have files of their own names.
        case = "more deaths/TERM_more deaths_seriatim_output.csv"
        (store.run_dir("a") / "output" / case).parent.mkdir()
        (store.run_dir("a") / "output" / case).write_text(
            "Policy_Number,MCEV_PVFP_BE\n001,7\n", encoding="utf-8"
        )
        cases = query | {"other": "a", "other_path": case}
        assert client.get(url, params=cases).json()["rows"][0]["diff"] == -3
        wrong = cases | {"other_path": "IFRS17_rollforward.csv"}
        assert client.get(url, params=wrong).status_code == 422
        for invalid in ({"path": "IFRS17_rollforward.csv"}, {"column": "Policy_Number"}):
            assert client.get(url, params=query | invalid).status_code == 422
        assert client.get(url, params=query | {"path": "../meta.json"}).status_code == 404
        store.update_meta("b", status="failed")
        assert client.get(url, params=query).status_code == 409


def test_products_in_two_currencies_have_no_total(tmp_path: Path) -> None:
    path = tmp_path / "IFRS17_rollforward.csv"
    path.write_text("Product,portfolio,csm_release\nTERM,X,-2\nWHOLE_LIFE,X,-7\n")
    held = {"TERM": "GBP", "WHOLE_LIFE": "USD"}

    def total(currencies: dict[str, str | None], **chosen: Any) -> dict[str, Any]:
        page = results.read_output(path, currencies=currencies, **chosen)
        found: dict[str, Any] = page["totals"]["CSM_RELEASE"]
        return found

    assert total(held) == {"value": None, "missing": 0, "currencies": ["GBP", "USD"]}
    assert total(held, filters=[("Product", "TERM")]) == {"value": -2, "missing": 0}
    assert total({"TERM": "GBP", "WHOLE_LIFE": "GBP"})["value"] == -9
    assert total({"TERM": "GBP", "WHOLE_LIFE": None})["value"] == -9
