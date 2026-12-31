"""Check the advertised modes against small generated run files."""

import json
from functools import cache

import polars as pl
import pytest

from avk import api, cli
from avk.demo.generate import generate
from avk.products.capabilities import RUN_MODES
from avk.products.registry import ProductRegistry
from avk.runs.build import build_identity
from avk.runs.capabilities import capability_manifest, config_support, require_support, support
from avk.runs.cases import SHOCK_NAMES, load_cases
from avk.runs.config import OutputRequestSpec, load_run_config
from avk.runs.ifrs17_rollforward_settings import BALANCES

CODES = ProductRegistry.default().codes()
MODES = (*RUN_MODES, "TechnicalProvisions")
FILES = dict(
    zip(
        MODES,
        ("valuation", "cases", "capital", "measurement", "rollforward", "provisions"),
        strict=True,
    )
)
SETTINGS = {"Basis_Version": "demo", "Currency": "INR", "Current_Curve": "reference_forward"}


@pytest.fixture(scope="module")
def books(tmp_path_factory):
    @cache
    def book(code):
        folder = tmp_path_factory.mktemp(code)
        generate(folder, code, 8, 209)
        return folder

    return book


@pytest.fixture(scope="module")
def matrix():
    return {p["code"]: p for p in capability_manifest()["products"]}


@pytest.mark.parametrize("code", CODES)
@pytest.mark.parametrize("mode", MODES)
def test_mode(books, matrix, code, mode):
    folder = books(code)
    path = folder / f"{FILES[mode]}.json"
    if path.exists():
        cfg = load_run_config(path)
    else:
        cfg = load_run_config(folder / "valuation.json")
        if mode == "TechnicalProvisions":
            if (folder / "capital.json").exists():
                cfg = load_run_config(folder / "capital.json")
            cfg = cfg.model_copy(update={"run_type": mode, "technical_provisions": SETTINGS})
        elif mode == "Cases":
            cfg = cfg.model_copy(
                update={
                    "cases": [
                        {"Name": "mortality", "Shocks": {"mortality": {"Multiplicative": 1.15}}}
                    ]
                }
            )
        elif mode.endswith("roll-forward"):
            cfg = cfg.model_copy(update={"run_type": "IFRS17", "ifrs17": {"Roll_Forward": {}}})
        else:
            cfg = cfg.model_copy(update={"run_type": mode})
    (answer,) = config_support(cfg)
    assert answer.mode == mode
    assert answer.supported == matrix[code]["modes"][mode]["supported"]
    if code == "UNIT_LINKED" and mode == "Cases":
        assert not answer.supported
        with pytest.raises(
            api.ConfigError, match="UNIT_LINKED does not support Cases: .*run a separate Valuation"
        ):
            api.check(cfg)
    elif path.exists() or mode == "Cases" or (mode == "TechnicalProvisions" and code in GENERAL):
        api.check(cfg)
        assert answer.supported
    elif code == "PARTICIPATING" and mode.endswith("roll-forward"):
        assert answer.supported
        api.check(_participating_rollforward(folder))
    else:
        with pytest.raises(api.ConfigError) as error:
            api.check(cfg)
        assert error.value.findings[0].code == "capability.unsupported"
        assert not answer.supported


GENERAL = {"TERM", "CREDIT_LIFE", *(c for c in CODES if c.endswith("_RIDER"))}


@pytest.mark.parametrize(
    "code,name",
    [
        ("PARTICIPATING", "participating_dynamic"),
        ("PARTICIPATING", "participating_static_paths"),
        ("UNIVERSAL_LIFE", "guarantee"),
    ],
)
def test_other_demos(books, code, name):
    api.check(books(code) / f"{name}.json")


@pytest.mark.parametrize("code", CODES)
def test_device_and_capital(code):
    assert support(code, device="gpu").reasons == (
        "GPU execution is not available in this release",
    )
    assert support(code, "StressCapital", output="policy_capital").supported == (
        code == "PARTICIPATING"
    )


def test_names():
    for answer, valid in [
        (support("?"), "TERM"),
        (support("TERM", "?"), "Valuation"),
        (support("TERM", device="?"), "cpu"),
        (support("TERM", basis="mc"), "be"),
        (support("TERM", output="?"), "aggregate"),
    ]:
        assert not answer.supported and valid in answer.reasons[0]
    assert support("TERM", output="CASHFLOWS_BE_RESERVES_BE").supported
    assert not support("UNIT_LINKED", "Sensitivities").supported
    assert support("TERM", "IFRS17", output="IFRS17_BEL_CURRENT").supported
    assert support("TERM", "TechnicalProvisions", output="risk_margin").supported
    assert support("TERM", cases=True, output="MCEV_BEL_BE_CHANGE").supported
    assert not support("TERM", cases=True, output="scenario_summary").supported


def test_optional_guarantees():
    paths = support("PARTICIPATING", "SolvencyII", output="solvency_ii_paths")
    assert paths.supported and "Participating_Shares" in " ".join(paths.conditions)
    for column in ("TAX_FACTOR", "TAX_BENEFIT_RAISED"):
        tax = support("US_UNIVERSAL_LIFE", output=column)
        assert tax.supported and "US_7702" in " ".join(tax.conditions)
        assert not support("US_UNIVERSAL_LIFE", "USGAAP", output=column).supported


def test_requests(books):
    cfg = load_run_config(books("TERM") / "valuation.json")
    for aggregate, output in [(False, "seriatim"), (True, "aggregate")]:
        request = OutputRequestSpec.model_validate({"Aggregate_Only": aggregate})
        multi = cfg.model_copy(
            update={
                "products_to_run": ("TERM", "CREDIT_LIFE"),
                "output_request": request,
                "output_seriatim_cf_flag": 0,
                "device": "gpu",
            }
        )
        assert [a.output for a in config_support(multi)] == [output, output]
        for gate in (require_support, api.check):
            with pytest.raises(api.ConfigError, match="GPU execution") as error:
                gate(multi)
            assert [(f.code, f.product) for f in error.value.findings] == [
                ("capability.unsupported", c) for c in multi.products_to_run
            ]


def test_public_manifest():
    manifest = api.capability_manifest()
    assert manifest["build"] == build_identity()
    assert len(json.loads(json.dumps(manifest))["products"]) == len(CODES)


def test_cli(capsys):
    assert cli.main(["capability-manifest", "TERM"]) == 0
    assert json.loads(capsys.readouterr().out) == json.loads(
        json.dumps(capability_manifest(["TERM"]))
    )


def _participating_rollforward(folder):
    """Use a continuing contract from the demo and zero opening balances."""
    data = json.loads((folder / "measurement.json").read_text())
    tables = data["Inputs"]["Replace"]
    held = (
        pl.read_csv(folder / "policies.csv")
        .filter((pl.col("Policy Start Date") < "2025-11-01") & (pl.col("Policy Status") == 0))
        .head(1)
    )
    held.write_csv(folder / "closing.csv")
    tables["policies_par"] = {"Path": str(folder / "closing.csv")}
    opening = folder / "opening.csv"
    held.with_columns(pl.lit("2025-11-30").alias("Valuation Date")).write_csv(opening)
    balances = folder / "balances.csv"

    held.select(
        pl.col("Product Code").alias("Product"),
        pl.col("Portfolio").alias("portfolio"),
        pl.col("Issue Cohort").alias("cohort"),
        pl.col("Profitability Group")
        .replace_strict({0: "onerous", 1: "no_significant_possibility", 2: "other"})
        .alias("profitability"),
        *(pl.lit(0.0).alias(name) for name in BALANCES),
    ).write_csv(balances)
    tables["opening_balances"] = {"Path": str(balances)}
    data["IFRS17"]["Roll_Forward"] = {
        "Opening": {"Valuation_Date": "2025-11-30", "Policy_Data": {"policies_par": str(opening)}},
        "Opening_Balances": "opening_balances",
    }
    path = folder / "par_rollforward.json"
    path.write_text(json.dumps(data))
    return path


@pytest.mark.parametrize("code", CODES)
def test_sensitivities(books, code):
    cfg = load_run_config(books(code) / "valuation.json")
    cases = [{"Name": "mortality", "Shocks": {"mortality": {"Multiplicative": 1.15}}}]
    cfg = cfg.model_copy(update={"run_type": "Sensitivities", "cases": cases})
    (answer,) = config_support(cfg)
    if code == "UNIT_LINKED":
        with pytest.raises(api.ConfigError, match="UNIT_LINKED supports"):
            api.check(cfg)
        assert not answer.supported
    else:
        api.check(cfg)
        assert answer.supported


def test_extension(monkeypatch):
    from avk.products.term.factory import TermFactory

    class CompanyFactory(TermFactory):
        code = "COMPANY"

    registry = ProductRegistry.default()
    registry.register(CompanyFactory())
    monkeypatch.setattr(ProductRegistry, "default", classmethod(lambda cls: registry))
    answer = support("COMPANY")
    assert answer.supported
    assert "the product declares no capabilities; its own checks apply" in answer.conditions
    assert not support("COMPANY", device="gpu").supported


def test_scope(matrix):
    assert matrix["UNIT_LINKED"]["modes"]["StressCapital"]["bases"] == ["mc"]
    assert matrix["PARTICIPATING"]["modes"]["IFRS17"]["bases"] == ["be"]
    assert support("TERM", "IFRS17", roll_forward=True, output="csm_closing").supported
    assert not support("TERM", "IFRS17", output="csm_closing").supported
    assert support("TERM", "StressCapital", output="liability_Base").supported
    assert sum(any("Entry age" in r for r in p["restrictions"]) for p in matrix.values()) == 10
    assert any("mortality shock" in r for r in matrix["CREDIT_LIFE"]["restrictions"])
    assert any("horizon" in c for c in support("TERM").conditions)


@pytest.mark.parametrize("code", [c for c in CODES if c != "UNIT_LINKED"])
def test_listed_shocks_are_the_ones_a_case_accepts(books, matrix, code):
    folder = books(code)
    cfg = load_run_config(folder / "valuation.json")
    accepted = []
    for shock in SHOCK_NAMES:
        case = {"Name": "probe", "Shocks": {shock: {"Additive": 0.01}}}
        try:
            load_cases(cfg.model_copy(update={"cases": [case]}), folder)
        except api.ConfigError:
            continue
        accepted.append(shock)
    assert matrix[code]["supported_shocks"] == sorted(accepted)


def test_unit_linked_lists_the_shocks_of_its_stress_runs(matrix):
    assert "equity" in matrix["UNIT_LINKED"]["supported_shocks"]
    assert "morbidity" not in matrix["UNIT_LINKED"]["supported_shocks"]
