"""One acceptance or rejection per cell of the NONPAR_SAVINGS and DEFERRED_ANNUITY capability
matrices: every run mode on the reserving and best-estimate bases."""

import json
import shutil
from pathlib import Path

import polars as pl
import pytest

from avk.api import ConfigError, capabilities, check, run
from avk.demo.generate import generate
from avk.products.capabilities import RUN_MODES

PRODUCTS = ("NONPAR_SAVINGS", "DEFERRED_ANNUITY")
LAYERS = {"reserving": "reserving", "be": "BE"}
SUPPORTED = {"Valuation", "Cases"}
CELLS = [(mode, basis) for mode in RUN_MODES for basis in LAYERS]
# The reserve each product reports on each basis, the step the cases compare, and whether
# the seriatim file holds it per policy.
RESERVES = {
    "NONPAR_SAVINGS": {
        "reserving": (
            "cashflows_opening_reserve_pp_reserving",
            "cashflows_gross_reserve_pp_reserving",
        ),
        "be": ("cashflows_opening_reserve_pp_BE", "cashflows_be_reserves_BE"),
    },
    "DEFERRED_ANNUITY": {
        "reserving": ("cashflows_reserve_reserving", "cashflows_reserve_reserving"),
        "be": ("cashflows_reserve_BE", "cashflows_reserve_BE"),
    },
}
IMPACT_STEP = {"NONPAR_SAVINGS": 1, "DEFERRED_ANNUITY": 0}
# The premium income each product reports on each basis.
PREMIUMS = {
    ("NONPAR_SAVINGS", "reserving"): "cashflows_premiums_reserving",
    ("NONPAR_SAVINGS", "be"): "cashflows_be_premiums_BE",
    ("DEFERRED_ANNUITY", "reserving"): "cashflows_premiums_reserving",
    ("DEFERRED_ANNUITY", "be"): "cashflows_premiums_BE",
}
REJECTED = {
    "StressCapital": {"Run_Type": "StressCapital", "Stress_Set": "stress-source.yaml"},
    "IFRS17": {"Run_Type": "IFRS17", "IFRS17": {"Reporting_Months": 6}},
    "IFRS17 roll-forward": {
        "Run_Type": "IFRS17",
        "IFRS17": {"Reporting_Months": 6, "Roll_Forward": {"Opening": {}}},
    },
}


class Books:
    """One small demo book per product, each run file run at most once per module."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.results: dict[tuple[str, str], Path] = {}

    def folder(self, product: str) -> Path:
        folder = self.root / product
        if not folder.exists():
            folder.mkdir()
            generate(folder, product, 20, 209)
        return folder

    def run_file(self, product: str, name: str, **settings: object) -> Path:
        folder = self.folder(product)
        cfg = json.loads((folder / "valuation.json").read_text())
        cfg.update({"Output_path": str(folder / "output" / name), **settings})
        path = folder / f"{name}.json"
        path.write_text(json.dumps(cfg, indent=2))
        return path

    def output(self, product: str, name: str, **settings: object) -> Path:
        """The output folder of a completed run, running it the first time."""
        if (product, name) not in self.results:
            run(self.run_file(product, name, **settings))
            self.results[product, name] = self.folder(product) / "output" / name
        return self.results[product, name]


@pytest.fixture(scope="module")
def books(tmp_path_factory) -> Books:
    return Books(tmp_path_factory.mktemp("savings_capabilities"))


@pytest.mark.parametrize("product", PRODUCTS)
def test_public_matrix_lists_every_cell(product):
    table = capabilities().filter(pl.col("Product") == product)
    assert table.height == len(CELLS)
    for mode, basis in CELLS:
        cell = table.filter((pl.col("Run_Mode") == mode) & (pl.col("Basis") == basis))
        assert cell["Supported"].to_list() == [mode in SUPPORTED]


@pytest.mark.parametrize("product", PRODUCTS)
@pytest.mark.parametrize(("mode", "basis"), [c for c in CELLS if c[0] == "Valuation"])
def test_valuation_reports_the_basis(books, product, mode, basis):
    output = books.output(product, "valuation")
    aggregate = pl.read_csv(output / f"{product}_Base_aggregate_output.csv")
    seriatim = pl.read_csv(output / f"{product}_Base_seriatim_output.csv")
    per_policy, _ = RESERVES[product][basis]
    assert seriatim.height == 20
    assert seriatim[per_policy].null_count() == 0 and seriatim[per_policy].sum() > 0
    assert aggregate[PREMIUMS[product, basis]][1:].sum() > 0
    if product == "DEFERRED_ANNUITY":
        # The book reserve at the valuation date is the sum of the policies' reserves.
        assert aggregate[per_policy][0] == pytest.approx(seriatim[per_policy].sum(), rel=1e-12)


@pytest.mark.parametrize("product", PRODUCTS)
@pytest.mark.parametrize(("mode", "basis"), [c for c in CELLS if c[0] == "Cases"])
@pytest.mark.parametrize("run_type", ["Valuation", "Sensitivities"])
def test_cases_report_the_basis(books, product, mode, basis, run_type):
    cases = json.loads((books.folder(product) / "cases.json").read_text())["Cases"]
    name = f"cases-{run_type}"
    output = books.output(product, name, Run_Type=run_type, Cases=cases)
    impact = pl.read_csv(output / "cases_impact.csv")
    _, metric = RESERVES[product][basis]
    assert impact["Product"].unique().to_list() == [product]
    assert impact["Case"].to_list() == ["Base", *(case["Name"] for case in cases)]
    # Each shock moves the reserve on this basis, and the base row is the base run's value.
    assert (impact[f"{metric}_change"][1:] != 0).all()
    base = pl.read_csv(output / f"{product}_Base_aggregate_output.csv")
    assert impact[metric][0] == base[metric][IMPACT_STEP[product]]


@pytest.mark.parametrize("product", PRODUCTS)
@pytest.mark.parametrize(("mode", "basis"), [c for c in CELLS if c[0] not in SUPPORTED])
def test_unsupported_mode_fails_in_preflight(books, tmp_path, product, mode, basis):
    """Rejected before any input is read: the policy table does not even exist."""
    folder = tmp_path / product
    shutil.copytree(books.folder(product), folder, ignore=shutil.ignore_patterns("output"))
    (folder / "policies.csv").unlink()
    cfg = json.loads((folder / "valuation.json").read_text())
    cfg.update({"Output_path": str(folder / "output" / "rejected"), **REJECTED[mode]})
    path = folder / "rejected.json"
    path.write_text(json.dumps(cfg, indent=2))
    with pytest.raises(ConfigError, match=f"{product} does not support {mode}; it supports"):
        check(path)
    with pytest.raises(ConfigError, match=f"does not support {mode}"):
        run(path)
    record = json.loads((folder / "output/rejected/run_record.json").read_text())
    assert record["status"] == "failed"
    assert not (folder / f"output/rejected/{product}_Base_aggregate_output.csv").exists()
