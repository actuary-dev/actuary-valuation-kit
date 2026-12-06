"""Excel replicas of AVK's projection for a policy testbed (`avk replicate`).

`capture` takes the testbed and scenario through AVK's own input gate and kernel;
`write_workbook` writes a workbook whose projection formulas are translated from the
product's compiled formulas (`avk.model.emit.excel`); `verify` recalculates a written
workbook outside Excel and compares every column of every testbed policy with AVK.
"""

from avk.replication.capture import MAX_POLICIES, Capture, capture
from avk.replication.workbook import REFERENCE_BUDGET, WorkbookResult, write_workbook

__all__ = [
    "MAX_POLICIES",
    "REFERENCE_BUDGET",
    "Capture",
    "WorkbookResult",
    "capture",
    "write_workbook",
]
