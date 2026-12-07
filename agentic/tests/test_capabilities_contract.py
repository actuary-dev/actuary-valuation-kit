"""The capability matrix agrees with the engine, probed through avk.api only.

product_capabilities.yaml is curated; these tests fail when the engine changes under it. Books
are the engine's own invented demo (20 policies). Nothing here projects or compiles, except the
opt-in `-m engine` test that shows gap G2 failing at run time.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import avk.api
import polars as pl
import pytest

from avk_agents.schemas.engine import ProductCapabilities
from avk_agents.semantic.registry import capabilities
from tests.conftest import SAVED

ALL_SHOCKS = {
    "mortality": {"Multiplicative": 1.1},
    "morbidity": {"Multiplicative": 1.1},
    "lapse": {"Multiplicative": 1.1},
    "expense": {"Multiplicative": 1.1},
    "inflation": {"Additive": 0.01},
    "interest": {"Additive": 0.01},
    "equity": {"Additive": 0.2},
}
RUN_FILES = {
    "Valuation": "valuation.json",
    "StressCapital": "capital.json",
    "IFRS17": "measurement.json",
}
MATRIX: dict[str, ProductCapabilities] = dict(capabilities().products.items())


@pytest.fixture(scope="module")
def listing() -> dict[str, avk.api.KernelInfo]:
    """Every registered product's kernel, listed (emitted and identified, not compiled)."""
    return {info.code: info for info in avk.api.compile([], listing=True)}


@pytest.fixture(scope="module")
def books(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    cli = Path(sys.executable).with_name("avk")
    root = tmp_path_factory.mktemp("books")
    for product in MATRIX:
        subprocess.run(
            [
                str(cli),
                "demo",
                "generate",
                str(root / product),
                "--product",
                product,
                "--count",
                "20",
                "--seed",
                "209",
            ],
            check=True,
            capture_output=True,
        )
    return {product: root / product for product in MATRIX}


def _accepted(config: Path) -> bool | str:
    try:
        avk.api.check(config)
    except avk.api.AvkError as error:
        return str(error)
    return True


def _variant(book: Path, name: str, **changes: object) -> Path:
    settings = json.loads((book / "valuation.json").read_text(encoding="utf-8"))
    settings.update(changes)
    path = book / f"{name}.json"
    path.write_text(json.dumps(settings), encoding="utf-8")
    return path


def _kernel_column(metric: str) -> tuple[str, str] | None:
    """cashflows_<name>_<basis> -> (name, basis); other metrics are written by the writer."""
    if not metric.startswith("cashflows_"):
        return None
    name, basis = metric.removeprefix("cashflows_").rsplit("_", 1)
    return name, basis.lower()


def test_matrix_covers_every_registered_product(listing: dict[str, avk.api.KernelInfo]) -> None:
    assert set(listing) == set(MATRIX)
    for code, info in listing.items():
        assert info.bases == MATRIX[code].bases, code
        assert info.identity is not None


@pytest.mark.parametrize("product", sorted(MATRIX))
def test_run_types_match_the_engine_gate(books: dict[str, Path], product: str) -> None:
    book, expected = books[product], MATRIX[product].run_types
    for run_type, run_file in RUN_FILES.items():
        assert (_accepted(book / run_file) is True) == (run_type in expected), run_type
    sensitivities = _variant(
        book,
        "sensitivities",
        Run_Type="Sensitivities",
        Cases=[{"Name": "probe", "Shocks": {"mortality": ALL_SHOCKS["mortality"]}}],
    )
    verdict = _accepted(sensitivities)
    assert (verdict is True) == ("Sensitivities" in expected), verdict


@pytest.mark.parametrize("product", sorted(MATRIX))
def test_supported_shocks_match_the_case_contract(books: dict[str, Path], product: str) -> None:
    accepted = {
        risk
        for risk, shock in ALL_SHOCKS.items()
        if _accepted(
            _variant(
                books[product], f"shock-{risk}", Cases=[{"Name": "probe", "Shocks": {risk: shock}}]
            )
        )
        is True
    }
    assert accepted == set(MATRIX[product].supported_shocks)


@pytest.mark.parametrize("product", sorted(p for p, c in MATRIX.items() if c.native_cases))
def test_case_impact_metrics_are_kernel_columns(
    listing: dict[str, avk.api.KernelInfo], product: str
) -> None:
    columns = set(listing[product].columns)
    metrics = MATRIX[product].case_impact_metrics
    assert metrics
    for metric in metrics:
        parsed = _kernel_column(metric)
        if parsed is not None:
            name, basis = parsed
            assert f"{name}@{basis}" in columns or name in columns, metric


@pytest.mark.parametrize(
    "product", sorted(p for p in MATRIX if (SAVED / p / "cases" / "cases_impact.parquet").exists())
)
def test_case_impact_metrics_match_the_saved_demo(product: str) -> None:
    frame = pl.read_parquet(SAVED / product / "cases" / "cases_impact.parquet")
    metrics = [c for c in frame.columns[2:] if not c.endswith(("_change", "_change_pct"))]
    assert tuple(metrics) == MATRIX[product].case_impact_metrics


def test_unit_linked_cannot_use_cases(
    listing: dict[str, avk.api.KernelInfo], books: dict[str, Path]
) -> None:
    """Gap G2, encoded: UNIT_LINKED has no native Cases or Sensitivities."""
    ul = MATRIX["UNIT_LINKED"]
    assert not ul.native_cases and ul.case_impact_metrics == ()
    assert "Sensitivities" not in ul.run_types
    # Root cause: the default case-impact metric of the other products is not a UL column.
    standard = MATRIX["TERM"].case_impact_metrics[0]
    assert standard == "cashflows_gross_reserve_pp_reserving"
    assert "gross_reserve_pp@reserving" in listing["TERM"].columns
    assert "gross_reserve_pp@reserving" not in listing["UNIT_LINKED"].columns
    # The engine refuses Sensitivities up front (its message understates the run types).
    sensitivities = _variant(
        books["UNIT_LINKED"],
        "ul-sensitivities",
        Run_Type="Sensitivities",
        Cases=[{"Name": "probe", "Shocks": {"interest": ALL_SHOCKS["interest"]}}],
    )
    assert _accepted(sensitivities) == "UNIT_LINKED supports the Valuation run type only"
    # ... but `check` still passes Valuation with Cases, which `run` cannot complete. If this
    # starts failing, the engine has closed G2 (enabler E1): update the matrix and the plan.
    cases = _variant(
        books["UNIT_LINKED"],
        "ul-cases",
        Cases=[{"Name": "probe", "Shocks": {"interest": ALL_SHOCKS["interest"]}}],
    )
    assert _accepted(cases) is True


@pytest.mark.engine
def test_unit_linked_cases_fail_at_run_time(books: dict[str, Path], tmp_path: Path) -> None:
    """Projects UNIT_LINKED (a cold compile takes minutes; set AVK_CACHE_DIR to a warm cache)."""
    assert os.environ.get("AVK_CACHE_DIR"), "set AVK_CACHE_DIR to the demo kernel cache"
    cases = _variant(
        books["UNIT_LINKED"],
        "ul-cases-run",
        Cases=[{"Name": "probe", "Shocks": {"interest": ALL_SHOCKS["interest"]}}],
    )
    output = tmp_path / "out"
    with pytest.raises(avk.api.ConfigError) as raised:
        avk.api.run(cases, output=output)
    assert str(raised.value) == (
        "UNIT_LINKED: impact measure cashflows_gross_reserve_pp_reserving is absent"
    )
    # The Base outputs were written before the failure.
    assert (output / "UNIT_LINKED_Base_aggregate_output.csv").is_file()
    assert json.loads((output / "run_record.json").read_text())["status"] == "failed"
