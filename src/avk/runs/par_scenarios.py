"""Build the participating fund scenario library from declared inputs."""

from dataclasses import replace
from pathlib import Path

from avk.assumptions.context import load_declared
from avk.esg.deterministic import DeterministicCurveESG
from avk.esg.library import write_parquet
from avk.esg.participating import par_scenarios
from avk.inputs.par_scenario_paths import FORMAT, TABLE, read_paths
from avk.products.participating.bindings import CODE, FUND_MIX_TABLE
from avk.products.participating.features import FUND_MIX_FIELDS, check_rules
from avk.products.participating.validation import (
    WEIGHT_TOLERANCE,
    equity_weight,
    expected_return,
    keyed_frame,
)
from avk.runs.check import _resolve_inputs, _scenario_curves, _scenario_variables, run_factory
from avk.runs.config import load_run_config
from avk.runtime.errors import InputError


def generate_par_scenarios(run_file: Path, output: Path) -> Path:
    cfg = load_run_config(run_file)
    factory = run_factory(cfg)
    if factory.code != CODE:
        raise InputError("scenarios participating requires the PARTICIPATING product")
    spec = factory.assumption_spec()
    spec.scenario_variables = _scenario_variables(cfg, spec)
    inputs = _resolve_inputs(cfg, run_file.resolve().parent)
    if inputs.format_of(TABLE) != FORMAT:
        raise InputError(f"{TABLE}: expected {FORMAT}")
    paths = read_paths(inputs.read(TABLE))
    required = {FUND_MIX_TABLE, *(v.curve for v in spec.scenario_variables)}
    spec = replace(spec, tables={name: spec.tables[name] for name in required})
    assumptions = load_declared(spec, inputs, cfg)
    expense = spec.load_parameters(inputs).variables.get("investment_expense")
    if expense is None or not 0 <= expense <= 1:
        raise InputError("investment_expense must be present and in [0, 1]")
    base = DeterministicCurveESG(spec.scenario_variables).generate(
        _scenario_curves(spec, assumptions), cfg.projection_term * 12
    )
    mix = keyed_frame(assumptions[FUND_MIX_TABLE].table)
    if issues := check_rules(mix, FUND_MIX_FIELDS, FUND_MIX_TABLE):
        raise InputError("\n".join(issues))
    if abs(float(mix["weight"].sum()) - 1) > WEIGHT_TOLERANCE:
        raise InputError("par_fund_mix: nonnegative weights must sum to one")
    scenarios = par_scenarios(
        base,
        paths,
        gross_return=expected_return(mix),
        equity_weight=equity_weight(mix),
        investment_expense=expense,
    )
    return write_parquet(scenarios, output)
