"""The experimental CUDA driver uses AVK's existing valuation executor."""

import json

import numpy as np
import pytest

import avk.runs.valuation as valuation
from avk.api import check, guarantee_cost
from avk.assumptions.lowering import lower
from avk.demo.generate import generate
from avk.model.executor import OutputRequest, project
from avk.model.kernel import KernelBuildError

pytestmark = pytest.mark.gpu

HULL_WHITE = {
    "Source": "generator",
    "Generator": "HullWhiteRatesESG",
    "Settings": {
        "Scenarios": 3,
        "Seed": 2026,
        "Measure": "risk_neutral",
        "Mean_Reversion": 0.05,
        "Volatility": 0.01,
    },
}


@pytest.fixture
def cuda():
    cuda = pytest.importorskip("numba_cuda_mlir.cuda")
    if not cuda.is_available():
        pytest.skip("CUDA device and driver are required")
    return cuda


def test_term_projection_and_split_logical_blocks(tmp_path, cuda):
    from avk.model.emit.numba_cuda import CudaProjector

    path = generate(tmp_path / "term", "TERM", 1031, 209)
    config = json.loads(path.read_text())
    config["Projection_Term"] = 2
    config["Inputs"]["Scenarios"] = HULL_WHITE
    path.write_text(json.dumps(config))
    report = check(path)
    definition = valuation.run_factory(report.config).definition()
    cpu = valuation.product_kernel(definition)
    inputs = lower(
        report.contexts,
        report.points,
        report.scenarios,
        cpu,
        {**valuation.Valuation.parameters, **valuation.case_parameters(None, 24)},
    )
    bel = valuation.kernel_label(cpu, "bel", "be")
    request = OutputRequest(aggregate=(bel,), slices=((bel, 0),), grids=(bel,))
    expected = project(cpu, inputs, request)
    whole = project(
        CudaProjector(policy_tile=1024, path_tile=3).kernel(definition), inputs, request
    )
    split = project(
        CudaProjector(policy_tile=113, path_tile=2).kernel(definition),
        inputs,
        OutputRequest(aggregate=(bel,), slices=((bel, 0),), grids=(bel,), batch_size=607),
    )
    np.testing.assert_allclose(whole.aggregate, expected.aggregate, rtol=1e-9, atol=1e-5)
    np.testing.assert_allclose(whole.slices, expected.slices, rtol=1e-9, atol=1e-5)
    np.testing.assert_allclose(whole.grids, expected.grids, rtol=1e-9, atol=1e-5)
    np.testing.assert_array_equal(split.aggregate, whole.aggregate)
    np.testing.assert_array_equal(split.slices, whole.slices)
    np.testing.assert_array_equal(split.grids, whole.grids)

    limited = CudaProjector(memory_limit=1).kernel(definition)
    with pytest.raises(KernelBuildError, match="requires .* device bytes, 1 available"):
        project(limited, inputs, request)


def test_universal_life_floor_cost(tmp_path, cuda, monkeypatch):
    from avk.model.emit.numba_cuda import CudaProjector
    from avk.testing.parity import compare

    path = generate(tmp_path / "universal-life", "UNIVERSAL_LIFE", 128, 209)
    config = json.loads(path.read_text())
    config["Inputs"]["Scenarios"] = HULL_WHITE
    path.write_text(json.dumps(config))
    cpu = guarantee_cost(path, output=tmp_path / "cpu")
    projector = CudaProjector(policy_tile=64, path_tile=2)
    monkeypatch.setattr(valuation, "product_kernel", projector.kernel)
    gpu = guarantee_cost(path, output=tmp_path / "gpu")
    assert projector.timings.launch_seconds > 0
    assert cpu.cost > 0
    classes = dict.fromkeys(cpu.paths.columns, "value")
    classes.update(
        Scenario="identifier",
        Floor_Binding_Months="identifier",
        Weight="rate",
        Share_Of_Cost="rate",
        roi_average_10y="rate",
        roi_lowest_12m="rate",
    )
    compare(gpu.files[0], cpu.files[0], classes=classes).assert_ok()
    assert gpu.cost == pytest.approx(cpu.cost, rel=1e-6, abs=1e-5)
