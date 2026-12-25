"""A product made from term with an added basis, in the runs beyond valuations and cases."""

import json
from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from avk import api
from avk.extend.create import new_package
from avk.extend.held import moves_in_other_runs, results_that_move
from avk.extend.packages import on_trial, read_package

BASIS = """name = "Gross premium reserve"
key = "gpr"
method = "gross premium"
reinsurance = true
capital = true
held = {held}
[interest]
rate = 0.03
[mortality]
margin = 0.1
"""
RUNS = {"capital": "Stress capital", "measurement": "IFRS 17", "rollforward": "IFRS 17"}


def results(book: Path, code: str) -> dict[tuple[str, str], pl.DataFrame]:
    """Every table of the three runs, by kind of run and by name without the product's code."""
    found = {}
    for kind in RUNS:
        run = json.loads((book / f"{kind}.json").read_text(encoding="utf-8"))
        run["Products_to_run"] = [code]
        text = json.dumps(run)
        if kind == "rollforward":  # the opening balances are those of the product that runs
            balances = (book / "balances.csv").read_text(encoding="utf-8").replace("TERM", code)
            (book / f"balances-{code}.csv").write_text(balances, encoding="utf-8")
            text = text.replace("balances.csv", f"balances-{code}.csv")
        (book / f"{kind}-{code}.json").write_text(text, encoding="utf-8")
        out = book / "out" / code / kind
        api.run(book / f"{kind}-{code}.json", output=out)
        for file in out.rglob("*.csv"):
            name = file.relative_to(out).as_posix().replace(code, "")
            found[kind, name] = pl.read_csv(file, infer_schema_length=None)
    return found


@pytest.mark.slow
def test_only_the_listed_results_move_in_every_run(tmp_path: Path) -> None:
    api.generate_demo(tmp_path, "TERM", 300, 7)
    before = results(tmp_path, "TERM")
    for held in (False, True):
        (tmp_path / "basis.toml").write_text(BASIS.format(held=str(held).lower()), "utf-8")
        name = "term-held" if held else "term-beside"
        package = read_package(new_package(tmp_path, name, "TERM", basis=tmp_path / "basis.toml"))
        with on_trial(package):
            after = results(tmp_path, package.code)
        assert after.keys() == before.keys()
        moved: dict[str, set[str]] = {run: set() for run in RUNS.values()}
        for (kind, file), old in before.items():
            new = after[kind, file]
            assert set(old.columns) <= set(new.columns)
            moved[RUNS[kind]] |= {
                column
                for column in old.columns
                if not old[column].equals(new[column], null_equal=True)
                and column not in ("Product", "portfolio")  # they hold the product's code
                and not column.endswith(("_CHANGE", "_CHANGE_PCT"))  # of a listed result
            }
            if file.endswith("Base_aggregate_output.csv"):
                assert "CASHFLOWS_RESERVE_GPR" in new.columns
        if not held:
            assert moved == {"Stress capital": set(), "IFRS 17": set()}
            continue
        listed = moves_in_other_runs("TERM")
        assert moved["Stress capital"] == set(listed["Stress capital"])
        assert moved["IFRS 17"] == {*listed["IFRS 17"], *results_that_move("TERM")}


@pytest.mark.slow
def test_a_movement_is_explained_on_the_added_basis_too(tmp_path: Path) -> None:
    """Three months later, on lower interest: the walk of the new reserve leaves nothing out, and
    the walk of every result of term is the one that term itself has."""
    opening = api.generate_demo(tmp_path / "opening", "TERM", 60)
    closing = api.generate_demo(tmp_path / "closing", "TERM", 60)
    curve = closing.parent / "basis" / "interest_rates.csv"
    pl.read_csv(curve).with_columns(pl.col("value") - 0.005).write_csv(curve)
    (tmp_path / "basis.toml").write_text(BASIS.format(held="false").replace(
        "rate = 0.03", 'curve = "vroi"\nmargin = -0.005'), "utf-8")  # fmt: skip
    package = read_package(
        new_package(tmp_path, "term-moving", "TERM", basis=tmp_path / "basis.toml")
    )

    def walk(code: str, measures: list[str] | None = None) -> api.MovementExplanation:
        files = []
        for path in (opening, closing):
            run = json.loads(path.read_text(encoding="utf-8")) | {"Products_to_run": [code]}
            if path is closing:
                run["Valuation_Date"] = "2026-03-31"
            files.append(path.with_name(f"{code}.json"))
            files[-1].write_text(json.dumps(run), encoding="utf-8")
        return api.explain_movement(*files, measures=measures, output=tmp_path / code)

    usual = walk("TERM")
    with on_trial(package):
        new = walk(package.code)
    added = "CASHFLOWS_RESERVE_GPR"
    assert usual.reconciled and new.reconciled
    lines = new.walk.filter(pl.col("Measure") == added)
    assert lines["Value_After"].drop_nulls()[-1] > 0
    assert (lines.filter(pl.col("Category") == "economic")["Effect"] > 0).all()
    names = usual.walk["Measure"].unique().to_list()
    assert added not in names
    same = new.walk.filter(pl.col("Measure").is_in(names))
    assert_frame_equal(same.drop("Product"), usual.walk.drop("Product"), check_exact=True)
