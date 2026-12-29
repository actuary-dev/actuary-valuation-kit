"""The capability matrix agrees with the engine (plan sections 6.1 and 11, M0), via avk.api only.

product_capabilities.yaml is curated; these tests fail when the engine changes under it:

- in process, with no projection: against `avk.api.capabilities()` (the products that declare
  their run modes), `avk.api.compile(listing=True)` (products, bases and case-impact columns),
  `avk.api.output_dictionary()` (the seriatim step) and the saved demo tables (case-impact
  metrics and the capital step);
- through `avk.api.check` on invented 24-policy demo books: run types and shocks, which the
  products without a declaration still check themselves;
- opt-in, `-m engine`: every product runs every run type of its row on a 24-policy demo book
  through `avk.api.run`, and UNIT_LINKED's Cases still fail at run time (gap G2).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import avk.api
import polars as pl
import pytest
from avk.api import with_column_names

from avk_agents.analytics.tolerance import scale_of, within
from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.ingest import ingest_run
from avk_agents.config import Settings
from avk_agents.mcp_servers.actuarial_data.service import ActuarialDataService
from avk_agents.schemas.data import IdentityResult
from avk_agents.schemas.engine import ProductCapabilities
from avk_agents.schemas.tools import Principal
from avk_agents.semantic.registry import capabilities
from tests.conftest import REPOSITORY, SAVED, WITHOUT_SAVED_TABLES

RUNTIME_US_PRODUCTS = WITHOUT_SAVED_TABLES | {"US_UNIVERSAL_LIFE"}
POLICIES = 24
ALL_SHOCKS = {
    "mortality": {"Multiplicative": 1.1},
    "morbidity": {"Multiplicative": 1.1},
    "lapse": {"Multiplicative": 1.1},
    "expense": {"Multiplicative": 1.1},
    "inflation": {"Additive": 0.01},
    "interest": {"Additive": 0.01},
    "equity": {"Additive": 0.2},
}
PROBE_CASE = [{"Name": "probe", "Shocks": {"mortality": ALL_SHOCKS["mortality"]}}]
# The demo's own run file for a run type, where the demo writes one.
RUN_FILES = {
    "Valuation": "valuation.json",
    "StressCapital": "capital.json",
    "IFRS17": "measurement.json",
    "USReserves": "reserves.json",
    "USAnnuityReserves": "reserves.json",
}
PROBED_RUN_TYPES = (
    "Valuation",
    "Sensitivities",
    "StressCapital",
    "IFRS17",
    "TechnicalProvisions",
    "USReserves",
    "USAnnuityReserves",
)
MATRIX: dict[str, ProductCapabilities] = dict(capabilities().products.items())


@pytest.fixture(scope="module")
def listing() -> dict[str, avk.api.KernelInfo]:
    """Every registered product's kernel, listed (emitted and identified, not compiled)."""
    return {info.code: info for info in avk.api.compile([], listing=True)}


@pytest.fixture(scope="module")
def engine_matrix() -> pl.DataFrame:
    return avk.api.capabilities()


@pytest.fixture(scope="module")
def dictionary() -> pl.DataFrame:
    return avk.api.output_dictionary()


@pytest.fixture(scope="module")
def books(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """An invented demo book of 24 policies for every product, from the engine's generator."""
    cli = Path(sys.executable).with_name("avk.exe" if os.name == "nt" else "avk")
    root = tmp_path_factory.mktemp("books")

    def generate(product: str) -> None:
        folder, count = str(root / product), str(POLICIES)
        command = [str(cli), "demo", "generate", folder, "--product", product]
        command += ["--count", count, "--seed", "209"]
        subprocess.run(command, check=True, capture_output=True)

    with ThreadPoolExecutor(4) as pool:  # each command is a process of its own
        list(pool.map(generate, MATRIX))
    return {product: root / product for product in MATRIX}


def _accepted(config: Path) -> bool | str:
    try:
        avk.api.check(config)
    except avk.api.AvkError as error:
        return str(error)
    return True


def _variant(book: Path, name: str, base: str = "valuation.json", **changes: object) -> Path:
    settings = json.loads((book / base).read_text(encoding="utf-8"))
    settings.update(changes)
    path = book / f"{name}.json"
    path.write_text(json.dumps(settings), encoding="utf-8")
    return path


def _run_file(book: Path, run_type: str) -> Path:
    """A run file asking for `run_type` on the book: the demo's own where it writes one,
    otherwise its valuation file with the run type (and the settings that type needs)."""
    if run_type == "Sensitivities":
        return _variant(book, "probe-sensitivities", Run_Type="Sensitivities", Cases=PROBE_CASE)
    if run_type == "TechnicalProvisions":
        # docs/technical-provisions.md: the capital run file plus Technical_Provisions, whose
        # Current_Curve equals the stress set's discount curve.
        base = "capital.json" if (book / "capital.json").is_file() else "valuation.json"
        stress = json.loads((book / base).read_text(encoding="utf-8")).get("Stress_Set")
        # UNIT_LINKED and PARTICIPATING name a preset; the gate refuses them before reading it.
        inline = isinstance(stress, dict) and "Settings" in stress
        curve = stress["Settings"]["Discount_Curve"] if inline else "reference_forward"
        settings = {"Basis_Version": "illustrative", "Currency": "INR", "Current_Curve": curve}
        return _variant(
            book,
            "probe-technical-provisions",
            base,
            Run_Type="TechnicalProvisions",
            Technical_Provisions=settings,
        )
    own = book / RUN_FILES[run_type]
    if own.is_file():
        settings = json.loads(own.read_text(encoding="utf-8"))
        if settings["Run_Type"] == run_type:
            return own
    if run_type == "USAnnuityReserves":
        return _variant(
            book,
            f"probe-{run_type}",
            Run_Type=run_type,
            Valuation_Date="2026-12-31",
            US_Annuity_Reserves={
                "Starting_Yield": 0.04,
                "Asset_Term_Years": 7,
                "Reinvestment_Spread": 0.01,
            },
        )
    return _variant(book, f"probe-{run_type}", Run_Type=run_type)


def _kernel_column(metric: str) -> tuple[str, str] | None:
    """CASHFLOWS_<NAME>_<BASIS> -> (name, basis); other metrics are written by the writer."""
    if not metric.startswith("CASHFLOWS_"):
        return None
    name, basis = metric.removeprefix("CASHFLOWS_").rsplit("_", 1)
    return name.lower(), basis.lower()


def _impact_metrics(columns: list[str]) -> tuple[str, ...]:
    """The metrics of a cases_impact table: neither keys nor their changes."""
    return tuple(
        c
        for c in columns
        if c not in ("Product", "Case") and not c.endswith(("_CHANGE", "_CHANGE_PCT"))
    )


# In process, no projection ------------------------------------------------------------------


def test_matrix_covers_every_registered_product(
    listing: dict[str, avk.api.KernelInfo], engine_matrix: pl.DataFrame
) -> None:
    assert set(listing) == set(MATRIX) == set(engine_matrix["Product"])
    for code, info in listing.items():
        assert info.bases == MATRIX[code].bases, code
        assert info.identity is not None


def test_declared_capabilities_match_the_engine_matrix(engine_matrix: pl.DataFrame) -> None:
    """Products that declare their run modes in the engine (`Supported` not null) agree with
    the YAML mode by mode: Valuation, Cases (native Cases and Sensitivities), StressCapital,
    IFRS17 and any run type registered by name. Each supported mode covers all the product's
    bases, since the matrix records bases per product."""
    declared: dict[str, dict[str, set[str]]] = {}
    for row in engine_matrix.iter_rows(named=True):
        if row["Supported"] is None:
            continue
        modes = declared.setdefault(row["Product"], {})
        bases = modes.setdefault(row["Run_Mode"], set())
        if row["Supported"]:
            bases.add(row["Basis"])
    # UNIVERSAL_LIFE, NONPAR_SAVINGS, DEFERRED_ANNUITY, IMMEDIATE_ANNUITY and the United States
    # products declare theirs.
    assert len(declared) >= 6
    for product, modes in declared.items():
        caps = MATRIX[product]
        supported = {mode for mode, bases in modes.items() if bases}
        for mode in supported:
            # The statutory reserves are worked out on the reserving basis only.
            bases = (
                {"reserving"} if mode in ("USReserves", "USAnnuityReserves") else set(caps.bases)
            )
            assert modes[mode] == bases, (product, mode)
        expected: set[str] = {r for r in caps.run_types if r not in ("Valuation", "Sensitivities")}
        expected |= {"Valuation"} if "Valuation" in caps.run_types else set()
        expected |= {"Cases"} if caps.native_cases else set()
        assert supported - {"IFRS17 roll-forward"} == expected, product
        if "IFRS17 roll-forward" in supported:
            assert "IFRS17" in caps.run_types, product


def test_undeclared_products_keep_their_own_checks(engine_matrix: pl.DataFrame) -> None:
    """The others answer null for every mode; the `avk.api.check` probes below cover them."""
    for product, rows in engine_matrix.group_by("Product"):
        if rows["Supported"].null_count() == rows.height:
            assert rows["Basis"].null_count() == rows.height, product
            assert len(MATRIX[str(product[0])].run_types) > 0


@pytest.mark.parametrize("product", sorted(MATRIX))
def test_seriatim_step_matches_the_output_dictionary(
    dictionary: pl.DataFrame, product: str
) -> None:
    """Seriatim reserves and present values sit at seriatim_step; only the annualised premium
    is written at step 1 (gap G8)."""
    seriatim = dictionary.filter(
        (pl.col("Product") == product)
        & pl.col("Table").str.contains("seriatim")
        & (pl.col("Output").str.to_lowercase() != "annualised_premium")
    )
    assert seriatim.height > 0
    assert set(seriatim["Step"]) == {str(MATRIX[product].seriatim_step)}


@pytest.mark.parametrize(
    "product", sorted(p for p, c in MATRIX.items() if c.capital_step is not None)
)
def test_capital_step_matches_the_saved_demo(product: str) -> None:
    """The StressCapital case-impact row reports the aggregate total at capital_step, and at
    no other step (value class)."""
    folder = SAVED / product / "capital"
    impact = with_column_names(pl.read_parquet(folder / "cases_impact.parquet"))
    reported = impact.filter(pl.col("Case") == "StressCapital")["TOTAL_CAPITAL"][0]
    aggregate = with_column_names(
        pl.read_parquet(folder / f"{product}_StressCapital_aggregate_output.parquet")
    )
    totals = aggregate["TOTAL_CAPITAL"].to_list()
    scale = scale_of(totals)
    matching = [
        int(step)
        for step, value in zip(aggregate["Projection_Step"], totals, strict=True)
        if within("value", value, reported, scale)
    ]
    assert matching == [MATRIX[product].capital_step]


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


def test_every_native_cases_product_has_saved_case_impacts() -> None:
    saved = {p for p in MATRIX if (SAVED / p / "cases" / "cases_impact.parquet").is_file()}
    # PARTICIPATING's saved demo has no Cases run. Its metrics and those of the products without
    # saved tables are checked at run time.
    absent = {"PARTICIPATING"} | RUNTIME_US_PRODUCTS
    assert saved == {p for p, c in MATRIX.items() if c.native_cases} - absent
    assert not [p for p in RUNTIME_US_PRODUCTS if (SAVED / p).exists()]


@pytest.mark.parametrize(
    "product", sorted(p for p in MATRIX if (SAVED / p / "cases" / "cases_impact.parquet").exists())
)
def test_case_impact_metrics_match_the_saved_demo(product: str) -> None:
    frame = with_column_names(pl.read_parquet(SAVED / product / "cases" / "cases_impact.parquet"))
    assert _impact_metrics(frame.columns) == MATRIX[product].case_impact_metrics


# avk.api.check probes on invented demo books ----------------------------------------------


@pytest.mark.parametrize("product", sorted(MATRIX))
def test_run_types_match_the_engine_gate(books: dict[str, Path], product: str) -> None:
    book, expected = books[product], MATRIX[product].run_types
    for run_type in PROBED_RUN_TYPES:
        verdict = _accepted(_run_file(book, run_type))
        assert (verdict is True) == (run_type in expected), (run_type, verdict)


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
    caps = MATRIX[product]
    # Without native Cases the engine refuses every case; its stress runs still take the shocks.
    assert accepted == (set(caps.supported_shocks) if caps.native_cases else set())
    (entry,) = avk.api.capability_manifest([product])["products"]
    assert set(entry["supported_shocks"]) == set(caps.supported_shocks)


def test_unit_linked_cannot_use_cases(
    listing: dict[str, avk.api.KernelInfo], books: dict[str, Path]
) -> None:
    """Gap G2, encoded: UNIT_LINKED has no native Cases or Sensitivities."""
    ul = MATRIX["UNIT_LINKED"]
    assert not ul.native_cases and ul.case_impact_metrics == ()
    assert "Sensitivities" not in ul.run_types
    # Root cause: the default case-impact metric of the other products is not a UL column.
    standard = MATRIX["TERM"].case_impact_metrics[0]
    assert standard == "CASHFLOWS_GROSS_RESERVE_PP_RESERVING"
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
    # Valuation with Cases is refused up front too, with the way round it. If this starts
    # failing, the engine has closed G2 (enabler E1): update the matrix and the plan.
    cases = _variant(
        books["UNIT_LINKED"],
        "ul-cases",
        Cases=[{"Name": "probe", "Shocks": {"interest": ALL_SHOCKS["interest"]}}],
    )
    refusal = _accepted(cases)
    assert isinstance(refusal, str) and "UNIT_LINKED does not support Cases" in refusal


# Opt-in: projections ---------------------------------------------------------------------------


@pytest.mark.engine
@pytest.mark.parametrize("product", sorted(MATRIX))
def test_every_run_type_completes(books: dict[str, Path], tmp_path: Path, product: str) -> None:
    """Each run type of the product's row projects a 24-policy book to completion, and the
    outputs agree with the row: case-impact metrics for Cases, the capital step for
    StressCapital. StressCapital, IFRS 17 and TechnicalProvisions compile their own kernels
    on first use; set AVK_CACHE_DIR to a warm cache."""
    assert os.environ.get("AVK_CACHE_DIR"), "set AVK_CACHE_DIR to the demo kernel cache"
    caps = MATRIX[product]
    for run_type in caps.run_types:
        output = tmp_path / run_type
        config = _run_file(books[product], run_type)
        avk.api.run(config, output=output)
        record = json.loads((output / "run_record.json").read_text(encoding="utf-8"))
        assert record["status"] == "completed", run_type
        if run_type == "Sensitivities":
            impact = pl.read_csv(output / "cases_impact.csv", n_rows=0)
            assert _impact_metrics(impact.columns) == caps.case_impact_metrics
        if run_type == "StressCapital":
            impact = pl.read_csv(output / "cases_impact.csv")
            reported = impact.filter(pl.col("Case") == "StressCapital")["TOTAL_CAPITAL"][0]
            aggregate = pl.read_csv(output / f"{product}_StressCapital_aggregate_output.csv")
            at_step = aggregate.filter(pl.col("Projection_Step") == caps.capital_step)
            assert within(
                "value",
                at_step["TOTAL_CAPITAL"][0],
                reported,
                scale_of(aggregate["TOTAL_CAPITAL"]),
            )
        if run_type == "TechnicalProvisions":
            _check_provisions_measures(output, config, product, tmp_path)
        if product in RUNTIME_US_PRODUCTS and run_type in (
            "Valuation",
            "USReserves",
            "USAnnuityReserves",
        ):
            _check_us_measures(output, run_type, product, tmp_path)


def _check_us_measures(output: Path, run_type: str, product: str, tmp_path: Path) -> None:
    """The data tool gives the two values of a valuation, and the amounts of us_reserves.csv."""
    if run_type == "Valuation":
        frame = pl.read_csv(output / f"{product}_Base_aggregate_output.csv")
        opening = frame.filter(pl.col("Projection_Step") == 0)
        columns = {
            "us.net_premium_reserve": "CASHFLOWS_NET_PREMIUM_RESERVE_RESERVING",
            "us.be_reserve": "CASHFLOWS_GROSS_PREMIUM_VALUE_BE",
        }
        if product.endswith("_ANNUITY"):
            columns = {
                "us_annuity.formula_reserve": "CASHFLOWS_FORMULA_RESERVE_RESERVING",
                "us_annuity.be_reserve": "CASHFLOWS_RESERVE_BE",
            }
        if product == "US_UNIVERSAL_LIFE":
            expected = {
                "us.net_premium_reserve": opening["CASHFLOWS_NET_PREMIUM_RESERVE_RESERVING"][0],
                "universal_life.be_reserve": frame.filter(pl.col("Projection_Step") == 1)[
                    "CASHFLOWS_BE_RESERVES_BE"
                ][0],
            }
        else:
            expected = {key: opening[column][0] for key, column in columns.items()}
    else:
        amounts = dict(pl.read_csv(output / "us_reserves.csv").select("Item", "Amount").rows())
        items = ("deterministic_reserve", "stochastic_reserve", "minimum_reserve")
        if run_type == "USAnnuityReserves":
            assert amounts["MINIMUM_RESERVE"] is not None
            expected = {f"us_annuity.{item}": amounts.get(item.upper()) for item in items}
        else:
            expected = {f"us.{item}": amounts[item.upper()] for item in items}
    principal = Principal(user_id="reader", products=(product,))
    settings = Settings(tmp_path / "home", REPOSITORY, principal, "offline")
    service = ActuarialDataService(settings, principal)
    build = EngineBuild(
        version=avk.api.version(), wheel="test-fixture.whl", wheel_sha256="a" * 64, commit=None
    )
    ref = ingest_run(service.store, output, build, purpose="Demo US", catalog=service.catalog)
    if product == "US_UNIVERSAL_LIFE" and run_type == "Valuation":
        later = service.get_measure(ref.run_id, "us.net_premium_reserve", step=12)
        assert not isinstance(later, list) and later.code == "capability", later
    for key, value in expected.items():
        result = service.get_measure(ref.run_id, key)
        assert isinstance(result, list), result
        if value is None and run_type == "USAnnuityReserves":
            assert result == [], key
        else:
            (actual,) = result
            assert value is not None and actual.value == value, key


def _check_provisions_measures(output: Path, config: Path, product: str, tmp_path: Path) -> None:
    """Plan 6.2. Sum only the product groups for each item, excluding the duplicate All/Total."""
    table = pl.read_csv(output / "technical_provisions.csv")
    items = {
        "gross_best_estimate",
        "reinsurance_recoverables",
        "risk_margin",
        "technical_provisions",
        "net_technical_provisions",
    }
    assert set(table["Item"]) == items
    principal = Principal(user_id="reader", products=(product,))
    settings = Settings(tmp_path / "home", REPOSITORY, principal, "offline")
    service = ActuarialDataService(settings, principal)
    build = EngineBuild(
        version=avk.api.version(), wheel="test-fixture.whl", wheel_sha256="a" * 64, commit=None
    )
    ref = ingest_run(service.store, output, build, purpose="Demo TP", catalog=service.catalog)
    product_rows = table.filter(pl.col("Product") == product)
    for item in sorted(items):
        amounts = product_rows.filter(pl.col("Item") == item)["AMOUNT"]
        expected = float(amounts.sum())
        assert amounts.len() > 0
        result = service.get_measure(ref.run_id, f"sii.{item}")
        assert isinstance(result, list), result
        (actual,) = result
        assert actual.shape == "scalar" and actual.value is not None
        assert actual.filters["Item"] == item
        assert within("value", actual.value, expected, scale_of(amounts), monetary=True)
    for key in ("sii.technical_provisions", "sii.net_technical_provisions"):
        identity = service.check_identity(ref.run_id, key)
        assert isinstance(identity, IdentityResult) and identity.holds, identity


def test_unit_linked_cases_are_refused_before_projection(
    books: dict[str, Path], tmp_path: Path
) -> None:
    cases = _variant(
        books["UNIT_LINKED"],
        "ul-cases-run",
        Cases=[{"Name": "probe", "Shocks": {"interest": ALL_SHOCKS["interest"]}}],
    )
    output = tmp_path / "out"
    with pytest.raises(avk.api.ConfigError, match="UNIT_LINKED does not support Cases"):
        avk.api.run(cases, output=output)
    assert not list(output.glob("*.csv"))
