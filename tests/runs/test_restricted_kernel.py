"""Restricted kernels compute a subset of columns bit for bit as the whole kernel does."""

import json

import numpy as np
import pytest

from avk.api import check, run
from avk.assumptions.lowering import lower
from avk.demo.generate import generate
from avk.model.compiler import restrict
from avk.model.executor import OutputRequest, project
from avk.model.kernel import emit_product
from avk.products.registry import ProductRegistry
from avk.runs.cases import case_parameters
from avk.runs.compile import product_ir, product_kernel
from avk.runs.stress_capital import StressCapital


def term():
    factory = ProductRegistry.default().for_code("TERM")
    return factory, factory.definition()


def test_restriction_keeps_the_dependency_closure_in_order_with_the_same_inputs():
    _, definition = term()
    ir = product_ir(definition)
    part = restrict(ir, [("bel_pp", None)])
    kept = {q.key for q in part.quantities if q.kind != "binding"}
    assert ("bel_pp", None) in kept
    assert len(kept) < sum(len(p.members) for p in ir.passes)
    for quantity in part.quantities:
        if quantity.kind != "binding":
            assert {(d.name, d.basis) for d in quantity.deps} <= kept | {
                q.key for q in part.quantities if q.kind == "binding"
            }
    # Members keep their relative order and their pass's direction.
    order = [(key, p.direction) for p in ir.passes for key in p.members if key in kept]
    assert order == [(key, p.direction) for p in part.passes for key in p.members]
    assert [p.index for p in part.passes] == list(range(len(part.passes)))
    whole = emit_product(definition, bases=ir.bases)
    restricted = emit_product(definition, bases=ir.bases, outputs=[("bel_pp", None)])
    assert restricted.identity != whole.identity
    for name in ("fields", "tables", "keymaps", "starts", "params", "scen_vars", "curves"):
        assert getattr(restricted.layout, name) == getattr(whole.layout, name), name
    with pytest.raises(ValueError, match="does not compute"):
        restrict(ir, [("no_such_column", None)])


def test_restricted_columns_equal_the_whole_kernel_bit_for_bit(tmp_path):
    factory, definition = term()
    report = check(generate(tmp_path, "TERM", 40, 209))
    assert report.points is not None and report.scenarios is not None
    computed = {q.key for q in product_ir(definition).quantities if q.kind != "binding"}
    roots = [
        next(key for key in ((column, basis), (column, None)) if key in computed)
        for column, basis in factory.capital_sources().values()
        if (column, basis) in computed or (column, None) in computed
    ]
    whole = product_kernel(definition)
    part = product_kernel(definition, outputs=roots)
    assert len(part.columns) < len(whole.columns)
    months = next(iter(report.scenarios.variables.values())).shape[1]
    parameters = {**StressCapital.parameters, **case_parameters(None, months)}

    def grids(kernel):
        inputs = lower(report.contexts, report.points, report.scenarios, kernel, parameters)
        projection = project(kernel, inputs, OutputRequest(grids=part.columns))
        assert projection.grids is not None
        return projection.grids

    np.testing.assert_array_equal(grids(part), grids(whole))


def test_stress_capital_restricted_run_equals_the_whole_kernel_run(tmp_path):
    """Diagnostics need every column, so that run uses the whole kernel: both write the
    same bytes."""
    config = generate(tmp_path, "TERM", 40, 209).with_name("capital.json")
    first = run(config)
    cfg = json.loads(config.read_text())
    cfg["Output_path"] += "-whole"
    whole_config = config.with_name("capital-whole.json")
    whole_config.write_text(json.dumps(cfg))
    second = run(whole_config, diagnostics=tmp_path / "diagnostics")
    restricted, whole = first.kernels["TERM"], second.kernels["TERM"]
    assert restricted != whole
    assert whole == product_kernel(term()[1]).identity
    files = {p.name: p.read_bytes() for p in first.files}
    assert files and files == {p.name: p.read_bytes() for p in second.files}
