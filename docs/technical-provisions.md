# Technical provisions (illustrative)

`Run_Type: TechnicalProvisions` values a book as a best estimate plus a cost-of-capital
risk margin. It shares its cashflows, curves, grouping and projected capital with the
IFRS 17 and stress-capital runs, so the three can be read side by side on one book.

**This run is an illustration, not a regulatory basis.** It does not implement the
technical-provisions rules of any jurisdiction, and no named preset exists. A named preset
would need its own source, version and effective date, reviewed by the maintainer.

## Basis version and scope

| Item | Value |
|---|---|
| Basis version | Supplied by the run file in `Basis_Version` and written on every output row and in the run record |
| Products | TERM, CREDIT_LIFE, ACCIDENTAL_DEATH_RIDER, DISABILITY_RIDER, CRITICAL_ILLNESS_RIDER (general-measurement products). UNIT_LINKED and PARTICIPATING are refused |
| Scenarios | One deterministic path |
| Currency | Supplied by the run file in `Currency`; amounts are not converted |
| As-of date | The run file's `Valuation_Date` |
| Groups | The product, split by an optional policy column `Group_Field` |

## Terminology

| Term | Meaning in this run |
|---|---|
| Gross best estimate | Present value of claims and claim expenses (month end) plus acquisition and maintenance expenses less premiums (month start), at `Current_Curve`. These are the IFRS 17 measurement cashflows, so on the same curve it equals the IFRS 17 current-rate BEL (`BEL_CURRENT`) |
| Reinsurance recoverables | Present value of expected reinsurance recoveries less reinsurance premiums at the same curve. Positive is an asset. It equals minus the IFRS 17 `RI_BEL_CURRENT` |
| Risk margin | The cost of holding the projected capital, discounted at `Current_Curve` |
| Technical provisions | Gross best estimate plus risk margin |
| Net technical provisions | Technical provisions less reinsurance recoverables |

Amounts are liabilities when positive, as in the IFRS 17 outputs. A profitable group
therefore has a negative best estimate.

The IFRS 17 run reports its own measures on its own basis. Its fulfilment cashflows add a
risk adjustment to the BEL, and its groups carry a contractual service margin or loss
component. Neither is an input to or output of this run.

## Capital: what is projected and what is supplied

Every future capital amount is **projected**. None is supplied.

- For each month of the projection, each group's insurance-risk requirement is projected
  from the `Stress_Set`, exactly as the StressCapital run projects it. A revaluation
  stress compares the stressed and base BEL per policy. Mass lapse and catastrophe value
  the strain over the base BEL per policy. A catastrophe counts a policy, as its BEL does, from
  the month end before its cover starts. Each is weighted by the lives in force. The
  lapse risks combine into their largest.
- The group's requirements combine with the `Correlation` matrix and the optional
  diversification floor. Operational risk, if declared, applies to the group's projected
  premiums and BEL.
- The supplied inputs are the stress set, its factors, the correlation matrix, the
  cost-of-capital rate and the cost loading. These are parameters, not capital amounts.

Market and counterparty-default risks are not included. Stress modules and scopes are not
supported. Capital is projected on the stress-capital basis, which is the product's own
best-estimate basis with its own discounting. The margin and best estimate are then
discounted at `Current_Curve`.

The margin charges `Cost_of_Capital_Rate × Cost_Loading / 12` of the capital held at the
end of each month from month 1, paid at that month end. The valuation-date capital itself
is not charged. This is the convention of the StressCapital run's `pv_cost_of_capital`
and the IFRS 17 cost-of-capital risk adjustment. With one group and `Capital_Pooling:
pooled`, the margin therefore equals the StressCapital run's `pv_cost_of_capital` at step
0 on the same curve.

## Diversification between groups

With `Capital_Pooling: group` (the default), each group's risks are combined on their own,
and the margins add up across groups. With `Capital_Pooling: pooled`, the groups' risk
requirements are added up by risk before the correlation applies. The pooled margin is
then shared among the groups in proportion to their standalone margins. The
diversification table always shows both, so the effect of pooling is visible whichever
setting the run reports.

## Settings

```json
"Run_Type": "TechnicalProvisions",
"Stress_Set": { "...": "as for StressCapital, with Correlation and Settings" },
"Technical_Provisions": {
  "Basis_Version": "illustrative-2026.1",
  "Currency": "INR",
  "Current_Curve": "reference_forward",
  "Group_Field": "IFRS_Profitability",
  "Capital_Pooling": "group"
}
```

`Basis_Version`, `Currency` and `Current_Curve` are required. `Group_Field` and
`Capital_Pooling` are optional. The stress set's `Settings.Discount_Curve` must equal
`Current_Curve`.

## Outputs

| File | Rows |
|---|---|
| `technical_provisions.csv` | One row per group and item (`gross_best_estimate`, `reinsurance_recoverables`, `risk_margin`, `technical_provisions`, `net_technical_provisions`), then the `All`/`Total` rows. Each row carries the basis version, currency, as-of date, pooling setting and policy count |
| `technical_provisions_capital.csv` | One row per group and projection step: each risk's requirement, undiversified, diversified and combined capital, operational risk, total capital, cost of capital and the margin at that step. `Capital_Source` is `projected`. The `All`/`Pooled` rows hold the pooled capital |
| `technical_provisions_diversification.csv` | Standalone and pooled margins by group and in total, and the diversification benefit |

The run record lists the measurement declaration under `measurements`. This covers the
framework, eligible products, group keys, currency, as-of date, scenario IDs and basis
version. The record also holds the stage timings.

## Two-group example on the demo book

The demo TERM book carries `IFRS_Profitability` with values `onerous` and `other`. Turn its
capital run into a technical-provisions run:

```python
import json
from pathlib import Path

from avk.api import run
from avk.demo.generate import generate

folder = Path("tp-demo")
generate(folder, "TERM", 2000, 209)
cfg = json.loads((folder / "capital.json").read_text())
cfg["Run_Type"] = "TechnicalProvisions"
cfg["Output_path"] = str(folder / "output" / "technical-provisions")
cfg["Technical_Provisions"] = {
    "Basis_Version": "illustrative-2026.1",
    "Currency": "INR",
    "Current_Curve": cfg["Stress_Set"]["Settings"]["Discount_Curve"],
    "Group_Field": "IFRS_Profitability",
}
(folder / "technical-provisions.json").write_text(json.dumps(cfg, indent=2))
run(folder / "technical-provisions.json")
```

The `onerous` group has a positive best estimate and the `other` group a negative one. The
demo's measurement reinsurance cashflows are negligible, so recoverables are close to
zero. Pooling the two groups' capital before diversifying gives a smaller total margin
than combining each group's capital on its own.

## Decisions for the maintainer

The following are illustration choices, recorded so that a maintainer can review them:

- the curve used for the best estimate and margin;
- capital projected from the stress set on the product's best-estimate basis;
- discount timing: capital from month 1, charged at each month end;
- diversification within groups by default, with pooling as an option;
- the terminology above.
