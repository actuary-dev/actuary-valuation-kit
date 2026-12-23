"""Every product's columns from the lane kernel equal the scalar formulas in every bit."""

import json
from dataclasses import replace

import numpy as np
import pytest

from avk.api import check
from avk.assumptions.lowering import lower
from avk.demo.generate import generate
from avk.model.executor import OutputRequest, project
from avk.model.kernel import compile_product
from avk.products.registry import ProductRegistry
from avk.runs.check import run_factory
from avk.runs.valuation import valuation_run_parameters
from tests.model.plain import assert_same_bits, plain_rows

POLICIES = 11  # a full lane and part of another
# Shorter projections where the product allows one; the others keep their demo term.
YEARS = {"UNIT_LINKED": 3, "PARTICIPATING": 6, "TERM": 12, "CREDIT_LIFE": 12}


def _inputs(folder, code):
    """Policies near the end of their terms, so that most months follow the last claim."""
    config = generate(folder, code, 300, 209)
    if code in YEARS:
        settings = json.loads(config.read_text())
        config.write_text(json.dumps(settings | {"Projection_Term": YEARS[code]}))
    report = check(config)
    definition = run_factory(report.config).definition()
    kernel = compile_product(definition, bases=tuple(definition.BASES))
    inputs = lower(
        report.contexts,
        report.points,
        report.scenarios,
        kernel,
        valuation_run_parameters(report.config),
    )
    fields = inputs.fields
    left = np.arange(300.0)
    if {"Policy_Term", "Duration_in_Months"} <= set(fields):
        left = fields["Policy_Term"] * 12 - fields["Duration_in_Months"]
    chosen = np.argsort(left, kind="stable")[:: 300 // (3 * POLICIES)][:POLICIES]
    return kernel, replace(
        inputs,
        fields={name: values[chosen] for name, values in fields.items()},
        keys={name: values[chosen] for name, values in inputs.keys.items()},
        policies=POLICIES,
    )


@pytest.mark.parametrize("code", ProductRegistry.default().codes())
def test_columns_equal_the_scalar_formulas(tmp_path, code):
    kernel, inputs = _inputs(tmp_path, code)
    request = OutputRequest(aggregate=kernel.columns, diagnostics=True)
    plain = project(replace(kernel, run_rows=plain_rows(kernel)), inputs, request)
    lanes = project(kernel, inputs, request)
    for k, name in enumerate(lanes.grid_columns):
        assert_same_bits(lanes.grids[:, k], plain.grids[:, k], name)
    assert_same_bits(lanes.aggregate, plain.aggregate, "totals")
