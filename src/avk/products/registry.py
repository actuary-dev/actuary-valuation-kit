"""Definition-layer factories selected by product code, including company entry points."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from datetime import date
from importlib import import_module
from types import MappingProxyType
from typing import Any

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.context import AssumptionContext, AssumptionSpec
from avk.inputs.policies import ModelPointAdapter
from avk.inputs.validation import Issue, PolicyValidator
from avk.model.data import ScenarioSet, Table
from avk.model.lang import Product
from avk.outputs.grid_report import GridReport
from avk.outputs.schema import OutputSchema
from avk.products.capabilities import Capabilities, matrix_rows
from avk.products.diagnostics import ProductDiagnostics
from avk.products.shock_scope import ShockChannel
from avk.runtime.errors import ConfigError
from avk.runtime.plugins import entry_points

STANDARD_SHOCKS = frozenset({"mortality", "morbidity", "lapse", "expense", "inflation", "interest"})


class ProductFactory(ABC):
    """Everything the run layer needs about one product code. Factories are stateless:
    per-run objects (the assumption spec, the adapter) are returned new on every call."""

    code: str
    policy_table: str  # logical name of the product's model-point table
    # Logical names of extra policy-level tables (for example fund holdings). The run reads
    # each once, validates it with `validator().validate_companions` and builds the adapter
    # with `companion_adapter` instead of `model_point_adapter`.
    companion_tables: tuple[str, ...] = ()
    optional_companion_tables: tuple[str, ...] = ()
    case_impact_step = 1
    case_impact_metrics: tuple[str, ...] = (
        "CASHFLOWS_GROSS_RESERVE_PP_RESERVING",
        "CASHFLOWS_NET_RESERVE_PP_RESERVING",
        "CASHFLOWS_BE_RESERVES_BE",
        "MCEV_BEL_BE",
        "MCEV_PVFP_BE",
        "MCEV_PV_PREMIUM_BE",
        "MCEV_FCC_BE",
        "MCEV_IFRS_BEL_BE",
        "CASHFLOWS_REQUIRED_SOLVENCY_CAPITAL_BE",
    )
    measurement_model = "GMM"
    recognition_issue_month_only = False
    supported_shocks = STANDARD_SHOCKS
    shock_channels: Mapping[str, tuple[ShockChannel, ...]] = MappingProxyType({})
    capital_step = 1
    capital_bel_sign = 1.0
    policy_capital_output: str | None = None
    # Settings the formulas declare and may never read, with the value that asks for nothing.
    unread_settings: Mapping[str, float] = MappingProxyType({})
    # Supported run modes and bases (`products/capabilities.py`); None keeps the product's
    # own run-type checks.
    capabilities: Capabilities | None = None

    @property
    def made_from(self) -> str:
        """The code of the built-in product whose rules this one follows: its own code for a
        built-in product, the starting product's for one made from it."""
        named = {(f"avk.products.{package}.factory", name): code
                 for code, (package, name) in BUILT_IN.items()}  # fmt: skip
        places = ((kind.__module__, kind.__name__) for kind in type(self).__mro__)
        return next((named[place] for place in places if place in named), self.code)

    @property
    def usable_shocks(self) -> frozenset[str]:
        """The shocks a run of this product alone accepts. A morbidity shock needs a product
        that reads morbidity rates, such as a rider or a term plan with illness cover."""
        if "morbidity" in self.assumption_spec().tables:
            return self.supported_shocks
        return self.supported_shocks - {"morbidity"}

    def required_companions(self, tables: Mapping[str, Table]) -> tuple[str, ...]:
        """Companion input names after the run's assumptions have been loaded."""
        return self.companion_tables

    def measurement_keys(self) -> dict[str, tuple[str, str | None]]:
        """Optional product-specific measurement grid sources."""
        return {}

    def nsp_threshold(self, parameters: Mapping[str, float]) -> tuple[str, float] | None:
        """Model-point field and fraction for the recognition profitability threshold."""
        return None

    def capital_sources(self) -> dict[str, tuple[str, str | None]]:
        """Kernel columns and bases for the standard stress measures."""
        return {"policy_month": ("policy_month", None)} | {
            name: (name, "be")
            for name in (
                "bel_pp",
                "bel",
                "premium_income",
                "lives_end",
                "lives_begin",
                "maturities",
                "sum_assured",
                "reins_sum_assured",
                "claim_stock",
                "sv",
            )
        }

    def recognition_tables(
        self,
        policies: pl.DataFrame,
        companions: Mapping[str, pl.DataFrame],
        snapshot_date: date,
    ) -> tuple[pl.DataFrame, Mapping[str, pl.DataFrame]]:
        """Supply policy inputs as of the month end before recognition."""
        return policies, companions

    def recognition_validator(self) -> PolicyValidator:
        """Validate the policy state supplied by recognition_tables."""
        return self.validator()

    @abstractmethod
    def definition(self, extensions: tuple[str, ...] = ()) -> type[Product]: ...

    @abstractmethod
    def model_point_adapter(self, tables: Mapping[str, Table]) -> ModelPointAdapter:
        """An adapter over this run's validated tables (from its assumption contexts)."""

    def companion_adapter(
        self, tables: Mapping[str, Table], companions: Mapping[str, pl.DataFrame]
    ) -> ModelPointAdapter:
        """An adapter over this run's validated tables and companion policy tables."""
        raise ConfigError(f"{self.code}: companion tables need a companion adapter")

    @abstractmethod
    def assumption_spec(self) -> AssumptionSpec: ...

    @abstractmethod
    def output_schema(self, run_type: str) -> OutputSchema: ...

    def valuation_output_schema(self, run_type: str, points: pl.DataFrame) -> OutputSchema:
        """Resolve optional valuation entries from the prepared book."""
        return self.output_schema(run_type)

    def valuation_extra_slices(
        self, scenarios: ScenarioSet
    ) -> dict[str, tuple[str, str | None, int]]:
        """Additional kernel slices by name, basis and step for supplemental reports."""
        return {}

    def valuation_supplements(
        self,
        scenarios: ScenarioSet,
        policy_numbers: pl.Series,
        slices: Mapping[str, npt.NDArray[np.float64]],
    ) -> tuple[dict[str, pl.DataFrame], tuple[str, ...]]:
        """Supplemental tables by file stem and run notes from path-by-policy slices."""
        return {}, ()

    def valuation_grid_report(
        self, run_type: str, scenarios: ScenarioSet, tables: Mapping[str, Table], months: int
    ) -> GridReport | None:
        """Optional supplemental report from consecutive grid batches."""
        return None

    @abstractmethod
    def validator(self) -> PolicyValidator: ...

    def aggregate_ratios(self, schema: OutputSchema) -> dict[str, tuple[str, str, str, float]]:
        """Book ratios: numerator, denominator, basis and numerator sign.

        Numerators are held amounts (including product reserve floors), never policy ratios.
        """
        sources = {
            "gross_reserve_pp": ("gross_reserve_amount", 1.0),
            "net_reserve_pp": ("net_reserve_amount", 1.0),
            "bel_pp": ("bel", -1.0),
            "ifrs_bel_pp": ("ifrs_bel", 1.0),
        }
        return {
            output: (
                sources[column][0],
                "eligible_reserve_lives",
                basis or "be",
                sources[column][1],
            )
            for output, column, basis in schema.entries
            if column in sources
        }

    def decrement_issues(
        self,
        contexts: Mapping[str, AssumptionContext],
        points: pl.DataFrame,
        parameters: Mapping[str, float | npt.NDArray[np.float64]],
        months: int,
    ) -> list[Issue]:
        """Final decrement probabilities outside [0, 1] on any basis, after the basis margins
        and the run parameters of one projection (a case's or a stress's shocks), checked
        before that projection. The default declares no rule."""
        return []

    def runoff_issues(self, points: pl.DataFrame, months: int) -> list[Issue]:
        """Policies whose required runoff (maturity and any settlement tail) extends past the
        projection, as warnings for a research projection. The default declares no rule."""
        return []

    def table_rules(self) -> Mapping[str, tuple[Any, ...]]:
        """Field rules (kind, allowed values, bounds, meaning) of keyed product tables, by
        logical name, for editors; validation applies them independently."""
        return {}

    def diagnostics(self) -> ProductDiagnostics:
        """Parity dumps; the default writes none."""
        return ProductDiagnostics()


# Each built-in product's package and factory: a product is imported when it is first used.
BUILT_IN = {
    "TERM": ("term", "TermFactory"),
    "ACCIDENTAL_DEATH_RIDER": ("rider", "AccidentalDeathFactory"),
    "CRITICAL_ILLNESS_RIDER": ("rider", "CriticalIllnessFactory"),
    "DISABILITY_RIDER": ("rider", "DisabilityFactory"),
    "CREDIT_LIFE": ("credit_life", "CreditLifeFactory"),
    "UNIT_LINKED": ("unit_linked", "UnitLinkedFactory"),
    "PARTICIPATING": ("participating", "ParticipatingFactory"),
    "IMMEDIATE_ANNUITY": ("immediate_annuity", "ImmediateAnnuityFactory"),
    "NONPAR_SAVINGS": ("savings", "NonparSavingsFactory"),
    "DEFERRED_ANNUITY": ("savings", "DeferredAnnuityFactory"),
    "UNIVERSAL_LIFE": ("universal_life", "UniversalLifeFactory"),
    "US_UNIVERSAL_LIFE": ("us_universal_life", "UsUniversalLifeFactory"),
    "US_TERM": ("us_life", "LevelTermFactory"),
    "US_WHOLE_LIFE": ("us_life", "WholeLifeFactory"),
    "US_FIXED_ANNUITY": ("us_annuity", "FixedAnnuityFactory"),
    "US_INCOME_ANNUITY": ("us_annuity", "IncomeAnnuityFactory"),
}


class ProductRegistry:
    def __init__(self) -> None:
        # None marks a built-in product that nothing has asked for yet.
        self._factories: dict[str, ProductFactory | None] = {}
        self._left_out: dict[str, str] = {}  # enabled packages that cannot be used, and why

    def register(self, factory: ProductFactory) -> None:
        if not isinstance(factory, ProductFactory) or not factory.code:
            raise ConfigError("A product factory must provide a nonempty code")
        if not getattr(factory, "policy_table", None):
            raise ConfigError(f"{factory.code}: a product factory must name its policy table")
        if factory.code in self._factories:
            raise ConfigError(f"Duplicate product code: {factory.code}")
        self._factories[factory.code] = factory

    def for_code(self, code: str) -> ProductFactory:
        try:
            factory = self._factories[code]
        except KeyError as exc:
            why = f" ({self._left_out[code]})" if code in self._left_out else ""
            raise ConfigError(f"Unknown product code: {code}{why}") from exc
        if factory is None:
            package, name = BUILT_IN[code]
            built_in: ProductFactory = getattr(
                import_module(f"avk.products.{package}.factory"), name
            )()
            self._factories[code] = factory = built_in
        return factory

    def codes(self) -> tuple[str, ...]:
        return tuple(sorted(self._factories))

    def capability_matrix(self) -> pl.DataFrame:
        """Product x run mode x basis: Supported is true or false where the product declares
        its capabilities, null where it keeps its own run-type checks."""
        return pl.DataFrame(
            matrix_rows((code, self.for_code(code).capabilities) for code in self.codes()),
            schema={
                "Product": pl.String,
                "Run_Mode": pl.String,
                "Basis": pl.String,
                "Supported": pl.Boolean,
            },
            orient="row",
        )

    @classmethod
    def default(cls, *, extensions: bool = True) -> "ProductRegistry":
        """The built-in and installed products, and the product packages this user enabled."""
        registry = cls()
        registry._factories.update(dict.fromkeys(BUILT_IN))
        for entry in entry_points(group="avk.products"):
            try:
                loaded = entry.load()
                registry.register(loaded() if isinstance(loaded, type) else loaded)
            except Exception as exc:
                raise ConfigError(f"Cannot load product entry point {entry.name}: {exc}") from exc
        if extensions:
            from avk.extend.packages import usable_factories

            for code, product in usable_factories():
                if isinstance(product, str):
                    registry._left_out[code] = product
                elif code not in registry._factories:
                    registry.register(product)
        return registry


def made_from(code: str) -> str:
    """`ProductFactory.made_from` by product code. A code that nothing has stays as it is."""
    if code in BUILT_IN:
        return code
    registry = ProductRegistry.default()
    return registry.for_code(code).made_from if code in registry.codes() else code
