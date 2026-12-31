"""Strict run configuration and product parameter loading."""

from collections.abc import Mapping
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import Field, PrivateAttr, ValidationError, field_validator, model_validator

from avk.assumptions.models import ProductParameters
from avk.inputs.registry import FrozenSpec, InputSpec
from avk.products.registry import made_from
from avk.runs.run_file import describe_errors, normalize, read_run_file
from avk.runs.scenario_statistics import Tail
from avk.runs.solvency_ii_settings import SolvencySettings
from avk.runs.us_annuity_settings import AnnuitySettings
from avk.runs.us_gaap_settings import ACCOUNTS, GaapSettings
from avk.runs.us_settings import UsReserveSettings
from avk.runtime.errors import ConfigError

ProductConfig = ProductParameters

RUN_TYPES = (
    "Valuation",
    "Sensitivities",
    "StressCapital",
    "IFRS17",
    "TechnicalProvisions",
    "USReserves",
    "SolvencyII",
    "USAnnuityReserves",
    "USGAAP",
)


class ScenarioSummary(FrozenSpec):
    percentiles: tuple[Annotated[float, Field(strict=True, ge=0, le=1)], ...] = Field(
        alias="Percentiles"
    )
    cte_levels: tuple[Annotated[float, Field(strict=True, ge=0, lt=1)], ...] = Field(
        alias="CTE_Levels"
    )
    tail: Tail = Field(alias="Tail")

    @model_validator(mode="after")
    def unique_levels(self) -> Self:
        for name, levels in (("Percentiles", self.percentiles), ("CTE_Levels", self.cte_levels)):
            if len(set(levels)) != len(levels):
                raise ValueError(f"{name} must not contain duplicate levels")
        return self


class OutputRequestSpec(FrozenSpec):
    """What a Valuation materialises and the resources it may use.

    `Aggregate_Only` writes the aggregate file (and any scenario summary) without per-policy
    files, so no policy slice or temporary file is allocated. A budget, when declared, is
    checked against the run's estimate before projecting; the run fails instead of starting
    when the estimate exceeds it. A memory budget also sizes the path tiles.
    """

    aggregate_only: bool = Field(False, alias="Aggregate_Only", strict=True)
    memory_budget_mib: int | None = Field(None, alias="Memory_Budget_MiB", gt=0, strict=True)
    disk_budget_mib: int | None = Field(None, alias="Disk_Budget_MiB", ge=0, strict=True)


class DynamicLapseBasis(FrozenSpec):
    enabled: bool = Field(alias="Enabled", strict=True)
    slope: float = Field(alias="Slope", strict=True, ge=0, allow_inf_nan=False)
    floor: float = Field(alias="Floor", strict=True, ge=0, allow_inf_nan=False)
    cap: float = Field(alias="Cap", strict=True, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def ordered_bounds(self) -> Self:
        if self.floor > self.cap:
            raise ValueError("Floor must be at most Cap")
        return self


class DynamicLapse(FrozenSpec):
    reserving: DynamicLapseBasis
    be: DynamicLapseBasis
    mc: DynamicLapseBasis


class Us7702(FrozenSpec):
    method: Literal["none", "corridor", "cash_value_test"] = Field(alias="Method")
    interest: float | None = Field(
        None, alias="Interest_Rate", strict=True, allow_inf_nan=False, gt=-1
    )
    mortality: str | None = Field(None, alias="Mortality_Table", min_length=1)

    @property
    def note(self) -> str:
        warning = (
            "The cash value test is an approximation. A short table can understate cover. "
            "Check maturity, interest and mortality. "
            if self.method == "cash_value_test"
            else ""
        )
        return (
            f"Section 7702 ({self.method}). {warning}Filter TAX_BENEFIT_RAISED to 1 in the "
            "seriatim file. AVK adds only the extra death claim to face for the guarantee. "
            "This estimate cannot establish tax qualification or VM-20 compliance. "
            "It excludes guideline premium limits, the seven-pay test, changes after issue "
            "and older-law reserves for pre-2020 policies."
        )

    @model_validator(mode="after")
    def basis(self) -> Self:
        if self.method == "cash_value_test":
            if self.interest is None:
                raise ValueError("Supply Interest_Rate for cash_value_test")
        elif self.interest is not None or self.mortality is not None:
            raise ValueError("Use Interest_Rate and Mortality_Table only with cash_value_test")
        return self


class RunConfig(FrozenSpec):
    valuation_date: date = Field(alias="Valuation_Date")
    fiscal_start_month: int = Field(ge=1, le=12, strict=True)
    projection_term: int = Field(alias="Projection_Term", gt=0, strict=True)
    run_type: str = Field(alias="Run_Type")
    products_to_run: tuple[str, ...] = Field(alias="Products_to_run", min_length=1)
    output_path: Path = Field(alias="Output_path")
    output_seriatim_cf_flag: Literal[0, 1] = Field(alias="Output_seriatim_cf_flag")
    batch_size: int = Field(alias="Batch_Size", gt=0, strict=True)
    currency: str | None = Field(
        None, alias="Currency", pattern=r"^[A-Z]{3}$", exclude_if=lambda value: value is None
    )
    scope_digest: str | None = Field(
        None,
        alias="Scope_Digest",
        pattern=r"^[a-f0-9]{64}$",
        exclude_if=lambda value: value is None,
    )
    root_folder: Path | None = None
    inputs: InputSpec | None = Field(None, alias="Inputs")
    cases: list[dict[str, Any]] | dict[str, str] | None = Field(None, alias="Cases")
    stress_set: str | dict[str, Any] | None = Field(None, alias="Stress_Set")
    ifrs17: dict[str, Any] | None = Field(None, alias="IFRS17")
    technical_provisions: dict[str, Any] | None = Field(None, alias="Technical_Provisions")
    us_reserves: UsReserveSettings | None = Field(
        None, alias="US_Reserves", exclude_if=lambda value: value is None
    )
    us_7702: Us7702 | None = Field(None, alias="US_7702", exclude_if=lambda value: value is None)
    solvency_ii: SolvencySettings | None = Field(
        None, alias="Solvency_II", exclude_if=lambda value: value is None
    )
    us_annuity_reserves: AnnuitySettings | None = Field(
        None, alias="US_Annuity_Reserves", exclude_if=lambda value: value is None
    )
    us_gaap: GaapSettings | None = Field(None, alias="US_GAAP", exclude_if=lambda v: v is None)
    scenario_summary: ScenarioSummary | None = Field(None, alias="Scenario_Summary")
    output_request: OutputRequestSpec | None = Field(None, alias="Output_Request")
    dynamic_lapse: DynamicLapse | None = Field(None, alias="Dynamic_Lapse")
    device: Literal["cpu", "gpu"] = Field("cpu", alias="Device")
    _path: Path | None = PrivateAttr(default=None)

    @model_validator(mode="before")
    @classmethod
    def dispatch_version(cls, data: Any) -> Any:
        """Accept a mapping of either run-file version (see `avk.runs.run_file`)."""
        return normalize(data, cls)[0] if isinstance(data, Mapping) else data

    @field_validator("us_7702")
    @classmethod
    def tax_choice(cls, value: Us7702 | None) -> Us7702 | None:
        return None if value and value.method == "none" else value

    @field_validator("valuation_date", mode="before")
    @classmethod
    def parse_date(cls, value: object) -> object:
        if isinstance(value, str):
            for pattern in ("%d-%m-%Y", "%Y-%m-%d"):
                try:
                    return datetime.strptime(value, pattern).date()
                except ValueError:
                    pass
        return value

    @field_validator("run_type")
    @classmethod
    def canonical_run(cls, value: str) -> str:
        if value not in RUN_TYPES:
            raise ValueError(f"Run_Type must be one of {', '.join(RUN_TYPES)}")
        return value

    @model_validator(mode="after")
    def valid_products(self) -> Self:
        if self.us_7702:
            if "US_UNIVERSAL_LIFE" not in self.products_to_run:
                raise ValueError("US_7702 requires US_UNIVERSAL_LIFE")
            if self.run_type == "USGAAP":
                raise ValueError(
                    "USGAAP cannot project the higher death benefit under US_7702. "
                    "Remove US_7702 or run a Valuation."
                )
            if self.output_request and self.output_request.aggregate_only:
                raise ValueError("Set Aggregate_Only to false to report policies raised by US_7702")
        if len(set(self.products_to_run)) != len(self.products_to_run):
            raise ValueError("Products_to_run must not contain duplicates")
        if (self.technical_provisions is not None) != (self.run_type == "TechnicalProvisions"):
            raise ValueError("Run_Type TechnicalProvisions requires Technical_Provisions settings")
        if (self.us_gaap is not None) != (self.run_type == "USGAAP"):
            raise ValueError("Run_Type USGAAP requires US_GAAP settings")
        if self.us_gaap is not None:
            if self.cases is not None:
                raise ValueError("Remove Cases from USGAAP")
            if (
                self.us_gaap.current_curve or set(self.products_to_run).difference(ACCOUNTS)
            ) and len(self.us_gaap.current_curve) != self.projection_term:
                raise ValueError("Supply one Current_Curve spot rate per projection year")
        if (self.us_annuity_reserves is not None) != (self.run_type == "USAnnuityReserves"):
            raise ValueError("Run_Type USAnnuityReserves requires US_Annuity_Reserves settings")
        if self.us_annuity_reserves is not None:
            if self.valuation_date.year < 2026:
                raise ValueError("For VM-22 set Valuation_Date to 1 January 2026 or later")
            if self.cases is not None:
                raise ValueError("Remove Cases from USAnnuityReserves")
        if (self.us_reserves is not None) != (self.run_type == "USReserves"):
            raise ValueError("Run_Type USReserves requires US_Reserves settings")
        if self.run_type == "USReserves" and self.cases is not None:
            raise ValueError(
                "Run_Type USReserves takes no Cases: change the inputs of a second run"
            )
        if (self.solvency_ii is not None) != (self.run_type == "SolvencyII"):
            raise ValueError("Run_Type SolvencyII requires Solvency_II settings")
        if self.scenario_summary is not None and self.run_type != "Valuation":
            raise ValueError("Scenario_Summary requires Run_Type Valuation")
        if self.output_request is not None:
            if self.run_type not in ("Valuation", "Sensitivities"):
                raise ValueError("Output_Request requires Run_Type Valuation or Sensitivities")
            if self.output_request.aggregate_only and self.output_seriatim_cf_flag == 1:
                raise ValueError(
                    "Output_Request Aggregate_Only writes no per-policy file; "
                    "set Output_seriatim_cf_flag to 0"
                )
        if self.dynamic_lapse is not None and (
            self.run_type not in ("Valuation", "SolvencyII")
            or not any(made_from(code) == "UNIT_LINKED" for code in self.products_to_run)
        ):
            raise ValueError("Dynamic_Lapse requires UNIT_LINKED in a Valuation or SolvencyII run")
        return self


def load_run_config(path: str | Path) -> RunConfig:
    """Read, version-dispatch and validate a run file (JSON for `.json`, otherwise YAML)."""
    path = Path(path).resolve()
    data, _ = read_run_file(path)
    try:
        canonical, version = normalize(data, RunConfig)
    except ValueError as exc:
        raise ConfigError(f"{path}: invalid run configuration: {exc}") from exc
    try:
        config = RunConfig.model_validate(canonical)
        config._path = path
    except ValidationError as exc:
        raise ConfigError(
            f"{path}: invalid run configuration: {describe_errors(exc, version)}"
        ) from exc
    return config
