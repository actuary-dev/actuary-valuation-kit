"""What moves when an added basis becomes the reserve held: known before anything is built."""

import re

from avk.extend.bases import HELD
from avk.extend.create import base_factory
from avk.modeldiff.model import Key, describe

# The other runs of a product made from term. The reserve held sets what is ceded each month, so
# the reinsurance held and the capital move with it. tests/extend/test_run_types.py measures both.
REINSURANCE_HELD = tuple(
    """RI_BEL_CURRENT RI_RA_CURRENT RI_BEL_LOCKED RI_RA_LOCKED PV_RECOVERIES RI_CSM_AT_RECOGNITION
    LOSS_RECOVERY_COMPONENT RI_CSM_NEW_BUSINESS LOSS_RECOVERY_COMPONENT_NEW_BUSINESS
    RI_CSM_INTEREST LOSS_RECOVERY_COMPONENT_INTEREST RI_CSM_EXPERIENCE
    LOSS_RECOVERY_COMPONENT_EXPERIENCE RI_CSM_RELEASE LOSS_RECOVERY_COMPONENT_RELEASE
    RI_CSM_CLOSING LOSS_RECOVERY_COMPONENT_CLOSING NB_RECOVERY_INTEREST EXPECTED_RI_BEL_LOCKED
    EXPECTED_RI_RA_LOCKED IFRS17_PV_RECOVERIES IFRS17_RI_BEL_CURRENT IFRS17_RI_BEL_LOCKED
    IFRS17_RI_CASHFLOW IFRS17_RI_PREMIUMS IFRS17_RI_RA_CURRENT IFRS17_RI_RA_LOCKED
    IFRS17_RI_RECOVERIES""".split()
)
CAPITAL = (
    *(f"CAPITAL_{risk}" for risk in ("MORTALITY", "LAPSE UP", "LAPSE DOWN", "MASS LAPSE")),
    *(f"CAPITAL_{risk}" for risk in ("EXPENSE", "LIFE CATASTROPHE", "LAPSE")),
    *("DIVERSIFIED_CAPITAL", "COMBINED_CAPITAL", "TOTAL_CAPITAL", "COST_OF_CAPITAL"),
    "PV_COST_OF_CAPITAL",
)


def moves_in_other_runs(base: str) -> dict[str, tuple[str, ...]]:
    """By kind of run, the results of `base` that move there beside those of a valuation."""
    if base != "TERM":
        return {}
    return {"IFRS 17": REINSURANCE_HELD, "Stress capital": CAPITAL}


def results_that_move(base: str) -> tuple[str, ...]:
    """Every valuation result of `base` that reads the reserve held, directly or through other
    formulas. A result that is not in this list cannot move."""
    factory = base_factory(base)
    model = describe(factory)
    readers: dict[Key, list[Key]] = {}
    for key, formula in model.formulas.items():
        for source in formula.columns:
            readers.setdefault(source, []).append(key)
    replaced = set(re.findall(r"@override\n    def (\w+)", HELD))
    moved = {key for key in model.formulas if key[0] in replaced}
    waiting = [*moved]
    while waiting:
        new = set(readers.get(waiting.pop(), ())) - moved
        moved |= new
        waiting += new
    schema = factory.output_schema("Valuation")
    ratios = factory.aggregate_ratios(schema)
    found = []
    for name, column, basis in schema.entries:
        read = {(column, one) for one in ((basis,) if basis else model.bases)}
        if name in ratios:
            numerator, _, on, _ = ratios[name]
            read.add((numerator, on))
        if read & moved:
            found.append(name)
    return tuple(found)
