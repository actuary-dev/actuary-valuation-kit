"""Result shapes of the data tools (plan section 6.2): roll-forward waterfalls and identities."""

from __future__ import annotations

from .provenance import EvidenceItem, Frozen, RunId


class BridgeStep(Frozen):
    name: str  # opening, new_business, ..., closing
    value: float  # exactly rounded sum over the group's rows


class WaterfallGroup(Frozen):
    keys: dict[str, str]  # group_by column -> value
    rows: int  # roll-forward rows in the group
    steps: tuple[BridgeStep, ...]
    residual: float  # opening + movements - closing, exactly rounded
    allowed: float  # value-class tolerance
    closes: bool


class Waterfall(Frozen):
    run_id: RunId
    measure: str  # semantic key, e.g. "ifrs.csm_bridge"
    balance: str  # csm, loss_component, ri_csm or loss_recovery_component
    group_by: tuple[str, ...]
    steps: tuple[EvidenceItem, ...]  # one per step, summed over every row in the run
    groups: tuple[WaterfallGroup, ...]  # sorted by their keys
    closes: bool  # every group and every row closes
    max_residual: float  # largest |residual| over the groups
    rows: int
    max_row_residual: float  # largest |residual| of a single roll-forward row
    release_sign: str  # sign convention of the release movement
    release_sign_holds: bool
    release_sign_violations: int  # rows whose release breaks its sign convention


class IdentityResult(Frozen):
    run_id: RunId
    measure: str
    total: EvidenceItem
    components: tuple[EvidenceItem, ...]
    residual: float  # total - (sum of components - sum of subtracted), exactly rounded
    allowed: float
    holds: bool
    subtracted: tuple[EvidenceItem, ...] = ()  # components the identity subtracts
