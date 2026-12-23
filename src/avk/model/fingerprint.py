"""Digests of everything a kernel call reads, by named part.

Two projections with equal digests, the same kernel and the same execution environment are
the same computation, so their results are equal bit for bit. The digests are taken of the
lowered arrays, after input files, mappings and settings have done their work: whatever
changes a number the kernel reads changes a digest, and nothing else does.
"""

import hashlib
from collections.abc import Mapping, Sequence

import numpy as np
import numpy.typing as npt

from avk.model.emit.common import BLOCK
from avk.model.executor import KernelInputs, OutputRequest
from avk.model.kernel import Kernel

# Policies digested at a time. A change makes every earlier digest useless, nothing worse.
DIGEST_POLICIES = 8 * BLOCK


class InputDigests:
    """Digests of one range of policies and paths.

    Call `add_policies` with consecutive chunks of `DIGEST_POLICIES` policies (the last may
    be shorter), then `add_paths` with consecutive paths, then `result` once."""

    def __init__(self, kernel: Kernel, request: OutputRequest) -> None:
        self.layout = kernel.layout
        self.per_policy = frozenset[str]().union(
            *(manifest.policy_schedules for manifest in kernel.manifest.values())
        )
        self.parts: dict[str, hashlib._Hash] = {}
        self._text("outputs", *request.aggregate, *(f"{k}@{step}" for k, step in request.slices))
        self.shared = False
        self.policies = self.paths = 0  # counted: a kernel may read nothing of either

    def _part(self, name: str) -> "hashlib._Hash":
        return self.parts.setdefault(name, hashlib.sha256())

    def _text(self, part: str, *items: object) -> None:
        self._part(part).update("".join(f"{item}\0" for item in items).encode())

    def _array(self, part: str, label: str, values: npt.NDArray[np.generic]) -> None:
        self._text(part, label, values.dtype.str, *values.shape)
        self._part(part).update(np.ascontiguousarray(values).data)

    def add_policies(self, inputs: KernelInputs) -> None:
        layout = self.layout
        self.policies += inputs.policies
        for name in layout.fields:
            self._array("policies", name, inputs.fields[name])
        for name, axis in layout.keymaps:
            self._array("policies", f"{name}/{axis}", inputs.keys[name, axis])
        for name, _ in layout.tables:
            if name in self.per_policy:  # one row for each policy of the chunk
                self._array("policies", name, inputs.tables[name].values)
        if not self.shared:
            self._add_shared(inputs)
            self.shared = True

    def _add_shared(self, inputs: KernelInputs) -> None:
        """What every policy and path reads."""
        layout = self.layout
        self._text("outputs", inputs.months)
        for name, _ in layout.tables:
            table = inputs.tables[name]
            if name not in self.per_policy:
                self._array(f"table {name}", name, table.values)
        for name, axis in layout.starts:
            part = "policies" if name in self.per_policy else f"table {name}"
            self._text(part, axis, inputs.tables[name].axes[axis].start)
        for basis in layout.bases:
            self._array(f"{basis} parameters", basis, inputs.params[basis])
        for name in layout.run_params:
            self._array("run parameters", name, np.array([inputs.run_params[name]]))
        for name, _ in layout.curves:
            part = "run parameters" if name in layout.monthly_params else f"curve {name}"
            self._array(part, name, inputs.curves[name])

    def add_paths(self, variables: Mapping[str, npt.NDArray[np.float64]], paths: range) -> None:
        self.paths += len(paths)
        for path in paths:
            for name in self.layout.scen_vars:
                self._array("scenarios", name, variables[name][path])

    def result(self) -> dict[str, str]:
        self._text("policies", self.policies)
        self._text("scenarios", self.paths)
        return {name: part.hexdigest() for name, part in sorted(self.parts.items())}


def changed_parts(now: Mapping[str, str], earlier: Mapping[str, str]) -> Sequence[str]:
    """The names of the parts that differ, appeared or disappeared."""
    return sorted(name for name in {*now, *earlier} if now.get(name) != earlier.get(name))
