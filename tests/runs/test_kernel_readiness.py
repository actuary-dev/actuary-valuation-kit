"""A kernel counts as compiled only when the next run would load it, and a run file's listed
kernels are the ones its run uses."""

import json
import os
from pathlib import Path

import pytest

import avk.model.kernel as kernels
import avk.model.native as native
from avk.api import run
from avk.demo.generate import generate
from avk.model.executor import KernelInputs, OutputRequest, project
from avk.model.kernel import compile_product, emit_product, is_compiled
from avk.model.lang import Component, Product
from avk.products.registry import ProductRegistry
from avk.runs.check import run_factory
from avk.runs.config import load_run_config
from avk.runs.readiness import run_kernels

DEFINITION = ProductRegistry.default().for_code("TERM").definition()
BASES = tuple(DEFINITION.BASES)


@pytest.fixture
def emitted(tmp_path, monkeypatch):
    """One small kernel of TERM in a cache of its own, unknown to this process."""
    monkeypatch.setenv("AVK_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(kernels.numba.config, "CACHE_DIR", str(tmp_path / "numba"))
    monkeypatch.setattr(kernels, "_LOADED", {})
    return emit_product(DEFINITION, bases=BASES, outputs=small())


def small():
    return {("age", None)}


def build():
    return compile_product(DEFINITION, bases=BASES, outputs=small())


def forget(monkeypatch):
    """What a new process knows: nothing but the files."""
    monkeypatch.setattr(kernels, "_LOADED", {})


def saved(folder: Path) -> list[Path]:
    return sorted((folder / "kernels").rglob("lanes-one-*.bin"))


def test_compiled_means_the_next_process_loads_it(emitted, monkeypatch):
    assert not is_compiled(emitted)
    assert not build().cache_hit
    assert is_compiled(emitted)  # held by this process
    forget(monkeypatch)
    assert is_compiled(emitted)  # held by the disk cache alone
    assert build().cache_hit


def test_an_incomplete_cache_is_not_a_compiled_kernel(tmp_path, emitted, monkeypatch):
    build()
    forget(monkeypatch)
    assert is_compiled(emitted)
    (file,) = saved(tmp_path)
    away = file.rename(file.with_suffix(".away"))
    assert not is_compiled(emitted)
    away.rename(file)
    assert is_compiled(emitted)
    with monkeypatch.context() as processor:
        processor.setattr(native.llvm, "get_host_cpu_name", lambda: "other")
        native._origin.cache_clear()
        assert not is_compiled(emitted)
    native._origin.cache_clear()
    assert is_compiled(emitted)


@pytest.mark.parametrize("damage", [b"", b"!", b"{}\n", None])
def test_a_damaged_driver_is_cold(tmp_path, emitted, monkeypatch, damage):
    build()
    forget(monkeypatch)
    (file,) = saved(tmp_path)
    file.write_bytes(file.read_bytes()[:-1] if damage is None else damage)
    assert not is_compiled(emitted)
    assert not build().cache_hit  # compiling stores the driver again
    forget(monkeypatch)
    assert is_compiled(emitted)


class Small(Component):
    CODE, LABEL, BASES, FIELDS = "SMALL", "Small", ("be",), ("a",)


class Before(Small, Product):
    def income(self, t):
        return self.policy.a * 2.0

    def outgo(self, t):
        return self.policy.a * 3.0


class Exchanged(Small, Product):
    def outgo(self, t):
        return self.policy.a * 2.0

    def income(self, t):
        return self.policy.a * 3.0


class Renamed(Small, Product):
    def fees(self, t):
        return self.policy.a * 2.0

    def cost(self, t):
        return self.policy.a * 3.0


@pytest.mark.parametrize("paths", [1, 2])
@pytest.mark.parametrize(
    ("changed", "expected"),
    [(Exchanged, {"outgo": 2.0, "income": 3.0}), (Renamed, {"fees": 2.0, "cost": 3.0})],
)
def test_a_saved_kernel_is_not_taken_for_a_product_with_other_names(
    tmp_path, monkeypatch, changed, expected, paths
):
    """Both products have the same numbered source, so also the same identity and folder."""
    monkeypatch.setenv("AVK_CACHE_DIR", str(tmp_path))
    inputs = KernelInputs({"a": [1.0]}, {}, {}, {"be": []}, {}, 1, paths, 1)

    def totals(definition):
        monkeypatch.setattr(kernels, "_LOADED", {})  # a new process
        kernel = compile_product(definition, bases=("be",))
        values = project(kernel, inputs, OutputRequest(kernel.columns)).aggregate[-1, :, 0]
        return kernel.identity, dict(zip(kernel.columns, values.tolist(), strict=True))

    identity, before = totals(Before)
    assert before == {"income": 2.0, "outgo": 3.0}
    assert totals(changed) == (identity, expected)
    assert totals(Before) == (identity, before)


def test_a_module_alone_is_an_interrupted_build(emitted):
    path = kernels._module_file("TERM", emitted.identity, emitted.source)
    assert not is_compiled(emitted)
    path.write_text(emitted.source + "\n", encoding="utf-8")  # not this kernel's source
    assert not is_compiled(emitted)


@pytest.mark.parametrize(
    ("name", "changes"),
    [
        ("run", {}),
        ("run", {"Run_Type": "Sensitivities"}),
        ("measurement", {}),
        ("measurement", {"Output_seriatim_cf_flag": 1}),
        ("capital", {"Projection_Term": 5}),
    ],
)
def test_the_listed_kernels_are_the_ones_the_run_uses(tmp_path, name, changes):
    made = generate(tmp_path, "TERM", 2, 209)
    file = made if name == "run" else made.with_name(f"{name}.json")
    if changes.get("Run_Type") == "Sensitivities":
        cases = tmp_path / "cases.csv"
        cases.write_text("Name,mortality.Multiplicative\nHigher,1.1\n")
        changes = {**changes, "Cases": {"CSV": str(cases)}}
    config = json.loads(file.read_text()) | {"Projection_Term": 1, **changes}
    file.write_text(json.dumps(config))
    listed = run_kernels(file)
    result = run(file, output=tmp_path / "out")
    assert {info.code: info.identity for info in listed} == dict(result.kernels)
    assert all(info.compiled for info in run_kernels(file))


def test_technical_provisions_list_their_own_kernel(tmp_path):
    from avk.runs import technical_provisions
    from avk.runs.readiness import _outputs

    file = generate(tmp_path, "TERM", 2, 209)
    config = load_run_config(file).model_copy(update={"run_type": "TechnicalProvisions"})
    factory = run_factory(config)
    kernel = technical_provisions._kernel(factory, "cpu")
    outputs = _outputs(config, factory, False)
    assert emit_product(factory.definition(), bases=BASES, outputs=outputs).identity == (
        kernel.identity
    )


def test_an_unreadable_driver_is_not_ready(tmp_path, emitted, monkeypatch):
    build()
    forget(monkeypatch)
    (driver,) = saved(tmp_path)
    if os.name == "nt":
        import _winapi

        handle = _winapi.CreateFile(str(driver), 0x80000000, 0, 0, 3, 0, 0)
        try:
            with pytest.raises(PermissionError), driver.open("rb"):
                pass
            assert not is_compiled(emitted)
        finally:
            _winapi.CloseHandle(handle)
    else:
        read_bytes = Path.read_bytes

        def deny(self):
            if self == driver:
                raise PermissionError
            return read_bytes(self)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "read_bytes", deny)
            assert not is_compiled(emitted)
    assert is_compiled(emitted)


def test_united_states_reserves_use_the_kernel_of_a_valuation(tmp_path):
    valuation = generate(tmp_path, "US_TERM", 2, 209)
    [reserves] = run_kernels(valuation.with_name("reserves.json"))
    assert reserves.identity == run_kernels(valuation)[0].identity
