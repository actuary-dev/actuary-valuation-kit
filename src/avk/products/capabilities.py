"""The product capability matrix: run modes a product supports and the bases each reports.

A run mode is what a run file asks of a product:

- `Valuation`: `Run_Type` Valuation without `Cases`;
- `Cases`: `Run_Type` Valuation or Sensitivities with `Cases`;
- `StressCapital`, `IFRS17` and `IFRS17 roll-forward` (`IFRS17.Roll_Forward` present);
- any run type a company registers, by its name.

A product that declares `Capabilities` is rejected during preflight, before any input is read,
for a mode it does not list. A product without a declaration keeps its own checks.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Protocol

from avk.runtime.errors import ConfigError

RUN_MODES = ("Valuation", "Cases", "StressCapital", "IFRS17", "IFRS17 roll-forward")


class ModeConfig(Protocol):
    @property
    def run_type(self) -> str: ...

    @property
    def cases(self) -> Any: ...

    @property
    def ifrs17(self) -> Any: ...


@dataclass(frozen=True)
class Capabilities:
    """Supported run modes, each with the bases it reports, out of the product's `bases`."""

    modes: Mapping[str, tuple[str, ...]]
    bases: tuple[str, ...]
    note: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "modes", MappingProxyType(dict(self.modes)))
        for mode, bases in self.modes.items():
            unknown = set(bases) - set(self.bases)
            if unknown or not bases:
                raise ValueError(f"{mode}: bases {sorted(unknown)} are not the product's bases")

    def supports(self, mode: str, basis: str | None = None) -> bool:
        return mode in self.modes and (basis is None or basis in self.modes[mode])


def run_mode(config: ModeConfig) -> str:
    """The run mode a run file asks for."""
    if config.run_type in ("Valuation", "Sensitivities"):
        cases = config.cases is not None or config.run_type == "Sensitivities"
        return "Cases" if cases else "Valuation"
    if config.run_type == "IFRS17":
        settings = config.ifrs17
        return (
            "IFRS17 roll-forward"
            if isinstance(settings, dict) and "Roll_Forward" in settings
            else "IFRS17"
        )
    return config.run_type


def require_supported(code: str, capabilities: Capabilities | None, config: ModeConfig) -> None:
    """Reject a run mode the product does not declare (no declaration: no restriction)."""
    if capabilities is None:
        return
    mode = run_mode(config)
    if not capabilities.supports(mode):
        supported = ", ".join(capabilities.modes) or "no run mode"
        note = f" ({capabilities.note})" if capabilities.note else ""
        raise ConfigError(f"{code} does not support {mode}; it supports {supported}{note}")


def matrix_rows(products: Iterable[tuple[str, Capabilities | None]]) -> list[dict[str, Any]]:
    """One row per product, run mode and basis: `Supported` is True, False, or None where the
    product declares no capabilities (its own checks apply)."""
    rows: list[dict[str, Any]] = []
    for code, capabilities in products:
        if capabilities is None:
            rows.extend(
                {"Product": code, "Run_Mode": mode, "Basis": None, "Supported": None}
                for mode in RUN_MODES
            )
            continue
        modes = (*RUN_MODES, *(m for m in capabilities.modes if m not in RUN_MODES))
        rows.extend(
            {
                "Product": code,
                "Run_Mode": mode,
                "Basis": basis,
                "Supported": capabilities.supports(mode, basis),
            }
            for mode in modes
            for basis in capabilities.bases
        )
    return rows
