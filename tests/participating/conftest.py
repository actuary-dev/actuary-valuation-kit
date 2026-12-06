"""A valid participating book covering every status and mode, and the demo tables."""

from datetime import date
from pathlib import Path

import polars as pl
import pytest

from avk.inputs.formats import FormatSpec, read
from avk.inputs.registry import BUILTIN_FORMATS
from avk.model.data import Axis
from avk.products.participating import features

BASIS = Path(__file__).resolve().parents[2] / "examples/demo/basis"
VALUATION = date(2025, 12, 31)
RULE = Axis("binding", "int", 0, 0, "clamp", "clamp", (), None)
KEYED = {
    "par_variants": features.VARIANT_FIELDS,
    "par_bonus_rates": features.BONUS_RATE_FIELDS,
    "par_regulation": features.REGULATION_FIELDS,
    "par_fund_mix": features.FUND_MIX_FIELDS,
}


def load_tables(folder: Path = BASIS) -> dict:
    """The participating tables as the run binds them (one field per year-key binding)."""

    def load(name, columns, units="mixed"):
        spec = FormatSpec(name, {"path": name}, (RULE,), columns, "PARTICIPATING", 372, units)
        return read(
            BUILTIN_FORMATS.get(name, "avk_parameters_v1"),
            pl.read_csv(folder / f"{name}.csv"),
            spec,
        )

    tables = {name: load(name, tuple(r.name for r in rules)) for name, rules in KEYED.items()}
    for rule in features.BONUS_SCALE_FIELDS:
        tables[f"par_bonus_scales/{rule.name}"] = load("par_bonus_scales", (rule.name,))
    tables["par_gsv_scales"] = load("par_gsv_scales", ("premium_rate",))
    tables["par_declared_rates"] = load("par_declared_rates", ("declared_rate",))
    tables["par_fund_curves"] = load(
        "par_fund_curves", ("par_fund_return", "expense_inflation_add"), "annual_effective"
    )
    tables["par_spot_rates"] = load("par_spot_rates", ("risk_free", "ifrs17"), "annual_effective")
    tables["product_parameters"] = load("product_parameters", ())
    return tables


def age_last_birthday(birth: date, start: date) -> int:
    return start.year - birth.year - ((start.month, start.day) < (birth.month, birth.day))


def policy(number: str, **fields) -> dict:
    start = date.fromisoformat(fields.pop("start", "2015-12-31"))
    birth = date.fromisoformat(fields.pop("birth", "1980-07-15"))
    row = {
        "Policy Number": number,
        "Product Code": "PARTICIPATING",
        "Product Variant": "PAR_ENDOWMENT",
        "Valuation Date": "2025-12-31",
        "Policy Start Date": start.isoformat(),
        "Policy Term (Years)": 20,
        "Premium Payment Term (Years)": 20,
        "Premium Frequency": 1,
        "Annualised Premium": 100000.0,
        "Sum Assured": 1000000.0,
        "Distribution Channel": 0,
        "Currency": "INR",
        "Date of Birth": birth.isoformat(),
        "Age at Policy Start": age_last_birthday(birth, start),
        "Gender": "M",
        "Smoking Status": "NS",
        "Underwriting Class": 0,
        "EMR": 1.0,
        "Flat Extra": 0.0,
        "Flat Extra Term (Years)": 0,
        "Policy Status": 0,
        "Status Date": start.isoformat(),
        "Revival Date": None,
        "Paid Up Sum Assured": 0.0,
        "Premiums Paid To Date": 1000000.0,
        "Instalments Paid": 10,
        "Vested Reversionary Bonus": 450000.0,
        "Opening Asset Share": 1300000.0,
        "Asset Share Scaling": 1.0,
        "Portfolio": "PAR",
        "Issue Cohort": start.year,
        "Profitability Group": 1,
        "Transition Approach": 0,
        "Measurement Model": "VFA",
        "Legal Entity": "AVK Life",
    }
    row.update(fields)
    return row


def valid_rows() -> list[dict]:
    return [
        # New business on the valuation date.
        policy(
            "PAR01",
            start="2025-12-31",
            birth="1990-06-15",
            **{
                "Annualised Premium": 90000.0,
                "Premiums Paid To Date": 0.0,
                "Instalments Paid": 0,
                "Vested Reversionary Bonus": 0.0,
                "Opening Asset Share": 0.0,
            },
        ),
        # Duration 18 months, annual: two instalments due.
        policy(
            "PAR02",
            start="2024-06-30",
            birth="1992-01-10",
            **{
                "Annualised Premium": 81000.0,
                "Sum Assured": 900000.0,
                "Premiums Paid To Date": 162000.0,
                "Instalments Paid": 2,
                "Vested Reversionary Bonus": 34200.0,
                "Opening Asset Share": 120000.0,
                "Gender": "F",
            },
        ),
        # Monthly mode, 72 months: modal factor 1.05.
        policy(
            "PAR03",
            start="2019-12-31",
            **{
                "Premium Frequency": 12,
                "Annualised Premium": 60000.0,
                "Sum Assured": 700000.0,
                "Premiums Paid To Date": 378000.0,
                "Instalments Paid": 72,
                "Smoking Status": "S",
            },
        ),
        # Limited pay (10 of 20 years), after its premium term.
        policy(
            "PAR04",
            start="2013-12-31",
            birth="1977-03-01",
            **{
                "Premium Payment Term (Years)": 10,
                "Annualised Premium": 200000.0,
                "Sum Assured": 1500000.0,
                "Premiums Paid To Date": 2000000.0,
                "Instalments Paid": 10,
            },
        ),
        # Reduced paid-up after four premiums.
        policy(
            "PAR05",
            start="2016-12-31",
            **{
                "Annualised Premium": 86000.0,
                "Sum Assured": 960000.0,
                "Policy Status": 1,
                "Status Date": "2020-12-31",
                "Paid Up Sum Assured": 192000.0,
                "Premiums Paid To Date": 344000.0,
                "Instalments Paid": 4,
            },
        ),
        # Revived: arrears settled, every instalment due is paid.
        policy(
            "PAR06",
            start="2017-12-31",
            **{
                "Policy Status": 2,
                "Status Date": "2021-01-31",
                "Revival Date": "2023-01-31",
                "Premiums Paid To Date": 800000.0,
                "Instalments Paid": 8,
            },
        ),
        # The second variant, half-yearly: modal factor 1.025.
        policy(
            "PAR07",
            start="2018-12-31",
            birth="1986-02-20",
            **{
                "Product Variant": "PAR_ENDOWMENT_PLUS",
                "Policy Term (Years)": 15,
                "Premium Payment Term (Years)": 15,
                "Premium Frequency": 2,
                "Annualised Premium": 134000.0,
                "Sum Assured": 1500000.0,
                "Premiums Paid To Date": 961450.0,
                "Instalments Paid": 14,
                "Distribution Channel": 1,
            },
        ),
        # Quarterly, 180 months: modal factor 1.03.
        policy(
            "PAR08",
            start="2010-12-31",
            birth="1968-11-30",
            **{
                "Policy Term (Years)": 25,
                "Premium Payment Term (Years)": 25,
                "Premium Frequency": 4,
                "Annualised Premium": 150000.0,
                "Sum Assured": 1800000.0,
                "Premiums Paid To Date": 2317500.0,
                "Instalments Paid": 60,
                "Flat Extra": 1.5,
                "Flat Extra Term (Years)": 5,
                "EMR": 1.5,
            },
        ),
    ]


def frame(rows: list[dict]) -> pl.DataFrame:
    return pl.DataFrame(
        rows, schema_overrides={"Revival Date": pl.String}, infer_schema_length=None
    )


def valid_book() -> pl.DataFrame:
    return frame(valid_rows())


@pytest.fixture
def book() -> pl.DataFrame:
    return valid_book()


@pytest.fixture(scope="session")
def par_tables() -> dict:
    return load_tables()


def par_policy(
    number="CORE", variant="PAR_ENDOWMENT", *, start="2025-12-31", birth="1981-05-01", **fields
):
    """A demo-basis row with modal premium history consistent with its duration."""
    from avk.demo.participating import VARIANTS
    from avk.products.participating.bindings import MODES

    row = policy(number, start=start, birth=birth, **{"Product Variant": variant, **fields})
    issued = date.fromisoformat(start)
    duration = (VALUATION.year - issued.year) * 12 + VALUATION.month - issued.month
    duration -= VALUATION.day < issued.day
    mode = row["Premium Frequency"]
    instalment = row["Annualised Premium"] * VARIANTS[variant][f"modal_factor_{MODES[mode]}"] / mode
    payable = row["Premium Payment Term (Years)"] * mode
    paid = fields.get("Instalments Paid", min(payable, (duration + 12 // mode - 1) // (12 // mode)))
    row.update({"Instalments Paid": paid, "Premiums Paid To Date": instalment * paid})
    if row["Policy Status"] == 1:
        row["Paid Up Sum Assured"] = row["Sum Assured"] * (paid / payable)
    if duration == 0:
        row["Opening Asset Share"] = fields.get("Opening Asset Share", 0.0)
        row["Vested Reversionary Bonus"] = fields.get("Vested Reversionary Bonus", 0.0)
    return row


def clock_rows():
    return [
        par_policy("CORE01"),
        par_policy("CORE02", start="2024-06-30", **{"Premium Frequency": 4}),
        par_policy("CORE03", start="2014-12-31", **{"Premium Payment Term (Years)": 10}),
        par_policy("CORE04", start="2025-05-31", **{"Premium Frequency": 12}),
        par_policy(
            "CORE05",
            start="2020-12-31",
            **{"Policy Status": 1, "Status Date": "2023-12-31", "Instalments Paid": 3},
        ),
        valid_rows()[5],
        valid_rows()[6],
    ]


@pytest.fixture(scope="session")
def par_run(tmp_path_factory):
    from avk.demo.generate import generate

    return generate(tmp_path_factory.mktemp("par-p2a"), "PARTICIPATING", 20, 209)


@pytest.fixture
def parity_rows(par_run):
    rows = pl.read_csv(par_run.parent / "policies.csv", infer_schema_length=None).to_dicts()
    return [*rows, *clock_rows()]


@pytest.fixture
def par_case(par_run):
    import json

    from avk.runs.check import check

    source = par_run.parent / "core-book.csv"
    config = par_run.with_name("core.json")

    def load(rows=None, *, input_paths=None, supplied=None, **fields):
        cfg = json.loads(par_run.read_text())
        frame([par_policy(**fields)] if rows is None else rows).write_csv(source)
        paths = {"policies_par": source, **(input_paths or {})}
        cfg["Inputs"]["Replace"].update({name: {"Path": str(p)} for name, p in paths.items()})
        if supplied is not None:
            cfg["Inputs"]["Scenarios"] = supplied
        config.write_text(json.dumps(cfg))
        return check(config)

    return load


@pytest.fixture
def action_paths(par_run, par_case, tmp_path):
    from avk.runs.scenarios import generate_par_scenarios

    path = generate_par_scenarios(par_run, tmp_path / "actions.parquet")
    supplied = {"Source": "parquet", "Path": str(path), "Settings": {"Measure": "deterministic"}}

    def load(rows):
        return par_case(rows, supplied=supplied)

    return load


@pytest.fixture(scope="session")
def par_kernel():
    from avk.products.participating.formulas import Participating
    from avk.runs.compile import product_kernel

    return product_kernel(Participating)


@pytest.fixture
def par_projection(par_kernel, par_case):
    def run(rows=None, *, report=None, **options):
        if report is None:
            report = par_case(rows)
        return project_par(par_kernel, report, **options)

    return run


def project_par(kernel, report, *, case=None, fields=None, scenarios=None, batch_size=None):
    from avk.assumptions.lowering import lower
    from avk.model.data import ModelPoints
    from avk.model.executor import OutputRequest, project
    from avk.runs.cases import case_parameters

    points = report.points
    assert points is not None
    if fields:
        points = ModelPoints(
            points.frame.with_columns(pl.lit(value).alias(name) for name, value in fields.items()),
            points.fields,
        )
    scen = report.scenarios if scenarios is None else scenarios
    assert scen is not None
    months = next(iter(scen.variables.values())).shape[1]
    ingredients = lower(report.contexts, points, scen, kernel, case_parameters(case, months))
    result = project(kernel, ingredients, OutputRequest(diagnostics=True, batch_size=batch_size))
    return ParGrids(dict(zip(result.grid_columns, result.grids.swapaxes(0, 1), strict=True)))


class ParGrids:
    """Diagnostics as (path, policy, month) arrays, including basis-invariant columns."""

    def __init__(self, columns):
        self.columns = columns

    def get(self, column, basis=None):
        label = f"{column}@{basis}"
        return self.columns[label if label in self.columns else column]

    def __call__(self, column, basis=None, *, policy=0, path=0):
        return self.get(column, basis)[path, policy]
