"""Stress modules, scopes and the two-stage capital contract."""

import json

import numpy as np
import polars as pl
import pytest

from avk.api import check, run
from avk.demo.participating import PARAMETERS
from avk.runs.cases import case_parameters
from avk.runs.scenarios import generate_par_scenarios
from avk.runtime.errors import AvkError

from .conftest import VALUATION, frame
from .oracle_inputs import STRESSES
from .p2a_parity import compare_book, parity_check
from .p3_diagnostics import demo_path_basis
from .test_ifrs17_run import compare_live_groups, live_group_rows, measurement_config
from .test_kernel_parity_p4 import project_oracle_book

MODULES = ("mortality", "discontinuance", "expense", "equity", "interest")
SCOPES = ("full", "nonhedgeable", "nonfinancial")


def capital_config(par_run, rows, *, batch=None):
    config = json.loads(par_run.with_name("capital.json").read_text())
    source = par_run.with_name("capital-book.csv")
    frame(rows).write_csv(source)
    config["Inputs"]["Replace"]["policies_par"] = {"Path": str(source)}
    if batch is not None:
        config["Batch_Size"] = batch
    path = par_run.with_name("capital-test.json")
    path.write_text(json.dumps(config))
    return path


def with_policy_capital(path, table, tmp_path, *, source=1):
    config = json.loads(path.read_text())
    inputs = config["Inputs"]["Replace"]
    parameters = pl.read_csv(inputs["product_parameters"]["Path"])
    parameters = parameters.filter(
        (pl.col("product") != "PARTICIPATING") | (pl.col("parameter") != "stress_capital_source")
    ).vstack(
        pl.DataFrame(
            {
                "product": ["PARTICIPATING"],
                "parameter": ["stress_capital_source"],
                "value": [float(source)],
            }
        )
    )
    params = tmp_path / "parameters-stage-two.csv"
    parameters.write_csv(params)
    inputs["product_parameters"] = {"Path": str(params)}
    if table is not None:
        inputs["par_policy_capital"] = {"Path": str(table)}
    result = path.with_stem(path.stem + "-stage-two")
    result.write_text(json.dumps(config))
    return result


def capital_comparisons(actual, results, comparison_folder):
    values = [result.risk_capital for result in results]
    expected = {"liability_Base": [r["liabilities"][0] for r in values]}
    for i, name in enumerate(STRESSES):
        expected[f"liability_{name}"] = [r["liabilities"][i + 1] for r in values]
        expected[f"capital_{name}"] = [r["increases"][i] for r in values]
    for i, name in enumerate(MODULES):
        expected[f"capital_module_{name}"] = [r["modules"][i] for r in values]
    for name, size in zip(SCOPES, (5, 4, 3), strict=True):
        diversified = [r["diversified" if name == "full" else name] for r in values]
        undiversified = [sum(r["modules"][:size]) for r in values]
        expected[f"capital_diversified_{name}"] = diversified
        expected[f"capital_undiversified_{name}"] = undiversified
        expected[f"capital_diversification_benefit_{name}"] = np.subtract(
            undiversified, diversified
        )
    expected = {name.upper(): np.asarray(value, dtype=float) for name, value in expected.items()}
    candidate = {name: actual[name].to_numpy() for name in expected}
    parity_check(
        comparison_folder, candidate, expected, dict.fromkeys(expected, "value")
    ).assert_ok()
    return {
        name: float(np.max(np.abs(candidate[name] - target))) for name, target in expected.items()
    }


def test_participating_stress_and_two_stage_run(par_run, parity_rows, par_projection, tmp_path):
    folder = par_run.parent / "basis"
    config = capital_config(par_run, parity_rows)
    base = check(config)
    settings = base.capital_settings
    correlations = tuple(map(tuple, settings.correlation))
    results = project_oracle_book(
        parity_rows,
        folder,
        VALUATION,
        base.scenarios,
        correlations=correlations,
        scenario_basis=demo_path_basis,
    )
    capital = run(config, write_policy_capital=True)
    table = next(path for path in capital.files if path.name == "par_policy_capital.csv")
    actual = pl.read_csv(next(p for p in capital.files if "seriatim" in p.name))
    maxima = capital_comparisons(actual, results, tmp_path)
    (tmp_path / "stress-parity-absolute.json").write_text(json.dumps(maxima, indent=2))
    for name in STRESSES:
        assert (actual[f"CAPITAL_{name}".upper()] >= 0).all()
    np.testing.assert_allclose(
        actual["CAPITAL_MODULE_MORTALITY"],
        np.hypot(actual["CAPITAL_MORTALITY_LEVEL"], actual["CAPITAL_MORTALITY_CATASTROPHE"]),
        rtol=1e-15,
        atol=1e-10,
    )
    np.testing.assert_array_equal(
        actual["CAPITAL_MODULE_DISCONTINUANCE"],
        np.maximum(actual["CAPITAL_LAPSE_UP"], actual["CAPITAL_LAPSE_DOWN"]),
    )
    for scope in SCOPES:
        assert (
            actual[f"CAPITAL_diversified_{scope}".upper()]
            <= actual[f"CAPITAL_undiversified_{scope}".upper()]
        ).all()
    for wider, narrower in zip(SCOPES[:-1], SCOPES[1:], strict=True):
        assert (
            actual[f"CAPITAL_diversified_{wider}".upper()]
            >= actual[f"CAPITAL_diversified_{narrower}".upper()]
        ).all()

    expected = pl.DataFrame(
        {
            "Policy_Number": [row["Policy Number"] for row in parity_rows],
            "Nonfinancial_Capital": [r.risk_capital["nonfinancial"] for r in results],
            "Nonhedgeable_Capital": [r.risk_capital["nonhedgeable"] for r in results],
        }
    )
    oracle_table = tmp_path / "oracle-capital.csv"
    expected.reverse().write_csv(oracle_table)
    for path in (table, oracle_table):
        report = check(with_policy_capital(par_run.with_name("capital-test.json"), path, tmp_path))
        projection = par_projection(report=report)
        compare_book(
            tmp_path,
            projection,
            parity_rows,
            folder,
            VALUATION,
            report.scenarios,
            0,
            ifrs17="absolute",
            reference_results=results,
        )
        np.testing.assert_allclose(
            projection.get("crnhr")[0, :, 0], [r.mcev["crnhr"] for r in results], atol=1e-5, rtol=0
        )
        for source, output in (("vif", "vif_before_tvog"), ("value", "mcev_before_tvog")):
            np.testing.assert_allclose(
                projection.get(output)[0, :, 0] - np.array([r.mcev["tvog"] for r in results]),
                [r.mcev[source] for r in results],
                atol=1e-5,
                rtol=0,
            )
    config = measurement_config(par_run, live_group_rows(parity_rows, results))
    result = run(with_policy_capital(config, table, tmp_path))
    groups = pl.read_csv(next(path for path in result.files if "group_output" in path.name))
    maxima = compare_live_groups(groups, results, tmp_path)
    (tmp_path / "group-parity-absolute.json").write_text(json.dumps(maxima, indent=2))

    config = json.loads(par_run.read_text())
    library = generate_par_scenarios(par_run, tmp_path / "p4-paths.parquet")
    config["Inputs"]["Scenarios"] = {
        "Path": str(library),
        "Source": "parquet",
        "Settings": {"Measure": "deterministic"},
    }
    config["Inputs"]["Replace"]["policies_par"] = {
        "Path": str(par_run.with_name("capital-book.csv")),
    }
    path = par_run.with_name("stage-two-paths.json")
    path.write_text(json.dumps(config))
    output = run(with_policy_capital(path, oracle_table, tmp_path), output=tmp_path / "paths")
    support = pl.read_csv(next(p for p in output.files if "supportability" in p.name))
    ordered = support.filter(~pl.col("IS_TOTAL"))
    assert ordered["Policy_Number"].to_list() == expected["Policy_Number"].to_list()
    values = {
        "tvog": [r.mcev["tvog"] for r in results],
        "vif_after_tvog": [r.mcev["vif"] for r in results],
        "mcev_after_tvog": [r.mcev["value"] for r in results],
    }
    parity_check(
        tmp_path,
        {name: ordered[name.upper()] for name in values},
        {name: np.asarray(value, dtype=float) for name, value in values.items()},
        dict.fromkeys(values, "value"),
    ).assert_ok()


def test_policy_capital_is_required_only_when_selected(par_run, tmp_path):
    check(par_run)
    with pytest.raises(AvkError, match="par_policy_capital"):
        check(with_policy_capital(par_run, None, tmp_path))


def test_stress_assumptions_are_isolated(par_run, parity_rows, par_projection):
    report = check(capital_config(par_run, parity_rows[:1]))
    base = par_projection(report=report)
    months = report.config.projection_term * 12
    neutral = case_parameters(None, months)
    for case, (name, field, expected) in zip(
        report.cases,
        (
            ("mortality_level", "mortality_mult", 1 + PARAMETERS["stress_mortality_level"]),
            (
                "mortality_catastrophe",
                "mortality_add",
                np.r_[
                    0.0,
                    np.full(12, PARAMETERS["stress_mortality_catastrophe"]),
                    np.zeros(months - 13),
                ],
            ),
            ("lapse_up", "lapse_mult", 1 + PARAMETERS["stress_lapse_up"]),
            ("lapse_down", "lapse_mult", 1 - PARAMETERS["stress_lapse_down"]),
            ("expense_level", "expense_mult", 1 + PARAMETERS["stress_expense_level"]),
            ("expense_inflation", "inflation_add", PARAMETERS["stress_expense_inflation"]),
            ("equity", "equity_fall", PARAMETERS["stress_equity"]),
            ("interest_up", "interest_shift", PARAMETERS["stress_interest_up"]),
            ("interest_down", "interest_shift", -PARAMETERS["stress_interest_down"]),
        ),
        strict=True,
    ):
        assert case.name == name
        settings = case_parameters(case, months)
        changed = {
            key for key, value in settings.items() if not np.array_equal(value, neutral[key])
        }
        assert changed == ({field, "inflation_months"} if name == "expense_inflation" else {field})
        np.testing.assert_array_equal(settings[field], expected)
        stressed = par_projection(report=report.case_reports[name], case=case)
        np.testing.assert_array_equal(
            stressed("annual_discount_rate", "reserving"), base("annual_discount_rate", "reserving")
        )
        if name in ("interest_up", "interest_down"):
            for basis in ("be", "mc"):
                np.testing.assert_array_equal(
                    stressed("annual_discount_rate", basis),
                    base("annual_discount_rate", basis) + expected,
                )
        if name in ("lapse_up", "lapse_down"):
            rate = report.contexts["be"].params["paid_up_surrender_rate"]
            np.testing.assert_array_equal(
                stressed("pup_surrender_monthly", "be"), 1 - (1 - rate * expected) ** (1 / 12)
            )
        if name == "equity":
            weight = report.points.frame["F_equity_weight"][0]
            assert (
                stressed("fund_return", "be")[1] == base("fund_return", "be")[1] - expected * weight
            )
            np.testing.assert_array_equal(
                stressed("fund_return", "be")[2:], base("fund_return", "be")[2:]
            )


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        ("duplicate", "unique"),
        ("negative", "nonnegative"),
        ("missing", "every policy"),
        ("orphan", "unknown policy"),
    ],
)
def test_policy_capital_validation(par_run, tmp_path, damage, message):
    rows = pl.read_csv(par_run.with_name("policies.csv"))
    table = rows.select(
        pl.col("Policy Number").alias("Policy_Number"),
        pl.lit(200.0).alias("Nonfinancial_Capital"),
        pl.lit(250.0).alias("Nonhedgeable_Capital"),
    )
    if damage == "duplicate":
        table = table.vstack(table.head(1))
    elif damage == "negative":
        table = table.with_columns(pl.lit(-1.0).alias("Nonhedgeable_Capital"))
    elif damage == "missing":
        table = table.slice(1)
    else:
        table = table.vstack(table.head(1).with_columns(pl.lit("UNKNOWN").alias("Policy_Number")))
    path = tmp_path / "capital.csv"
    table.write_csv(path)
    with pytest.raises(AvkError, match=message):
        check(with_policy_capital(par_run, path, tmp_path))
