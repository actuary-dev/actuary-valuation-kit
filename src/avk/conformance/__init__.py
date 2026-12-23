"""Check how a product behaves on a run file, and compare it with independent figures."""

from avk.conformance.checks import Conformance, Finding, check_product
from avk.conformance.figures import Figure, load_figures

__all__ = ["Conformance", "Figure", "Finding", "check_product", "load_figures"]
