# Excel replica workbooks

`avk replicate` writes an Excel workbook that recalculates AVK's valuation projection for a
testbed of in-force policies, one policy at a time, in ordinary Excel formulas. Use it to:

- audit a run after the event, internally or externally, without reading Python;
- show how AVK values a policy, column by column and month by month;
- confirm that AVK's results are exactly what its stated formulas give.

The formulas are not written by hand. AVK compiles every product into a tree of formulas,
the same tree its projection kernel is built from, and the replica translates that tree into
Excel. A change to a product's cashflows, features or any shared formula reaches the
workbook the next time it is generated.

## Quick start

```sh
avk demo generate demo --product TERM --count 100
avk replicate demo/valuation.json --policies DEMO3 DEMO17 DEMO42 --output term-replica.xlsx
```

Open the workbook, go to **Control** and choose a policy in cell B4. Every projection sheet
recalculates for that policy, and **Checks** compares each column with AVK's own values.

## Choosing what to replicate

| Option | Meaning |
|---|---|
| `--policies P1 P2 ...` | The testbed: up to 50 named policies (Policy Number). |
| `--first N` | The book's first N policies instead (default: the first 50). |
| `--scenario ID` | The scenario path (default: the run's first). One path per workbook. |
| `--case NAME` | A Sensitivities case; its shocks become the run parameters. |
| `--product CODE` | The product, when the run file has several. One product per workbook. |
| `--basis NAME` | Only one basis (`reserving`, `be`, `mc`), plus the shared columns and whatever it reads on another basis. |
| `--reference auto\|all\|outputs\|none` | Which AVK values are stored for the checks (see below). |
| `--verify offline\|excel` | Recalculate the written workbook for every testbed policy and compare with AVK. |
| `--run-output FOLDER` | A completed run's output folder (or its seriatim file): the workbook reconciles AVK's results with that file for every testbed policy. |

The run file is the one used for the run being audited; the run type must be Valuation or
Sensitivities. The workbook passes through the same input gate as `avk run`, so a replica
can only be written from inputs that a run accepts.

## What the workbook holds

| Sheet | Content |
|---|---|
| ReadMe | Purpose, how to audit, conventions, limits and provenance. |
| Control | The policy selector, the verdict, headline results (Excel beside AVK), charts and links to the other sheets. |
| Annual | The selected policy's cash flows, survivors and liabilities, one row per projection year, from the monthly sheets. |
| Checks | Excel against AVK for the selected policy: seriatim results, key indices and every column. |
| Policy | The selected policy's kernel inputs, as named cells (`fld_...`, `key_...`). |
| Testbed | Every testbed policy, one row each: kernel fields, recomputed key indices, prepared values and the policy record as read. |
| AVK results | AVK's seriatim results for every testbed policy. |
| Parameters, Monthly, T &lt;table&gt; | Product and run parameters, the scenario path, curves and every assumption table the kernel reads. |
| Proj &lt;basis&gt; | The projection: one column per AVK column, one row per month, every cell a formula. |
| AVK &lt;basis&gt; | AVK's values for the selected policy, in the same cells as the projection. |
| Ref &lt;basis&gt; | AVK's values for the whole testbed (read by the AVK sheets). |
| AVK scales | Each column's largest absolute AVK value for every testbed policy (read by Checks). |
| Definitions, Constants | Every column's definition, AVK formula, Excel formula, source line and the outputs it feeds. |

Only one policy is projected at a time: switching the selector recalculates everything for
the chosen policy, so the workbook's size does not grow with the testbed.

Projection sheets are named for their basis: `Proj Shared`, `Proj Reserving`, `Proj Best
estimate` and `Proj Market consistent`, with an `AVK ...` and a `Ref ...` sheet for each. Rows
3 to 8 of each projection column give its component, readable name, AVK name, definition, AVK
formula and the source file and line of the formula; the outline button beside them folds the
last three away. Row 9 repeats the column's check status. Column A is the projection month and
column B the date it ends on; a line marks each new projection year. Inputs are named cells: `fld_` policy fields, `prm_` parameters, `run_`/`mth_` run parameters, `tbl_`
tables, `crv_` curves and `scn_` scenario variables, so a formula reads like its source.

## Reading the workbook

Colours follow the role of a cell on every sheet: blue on cream is an input, black a formula,
teal a formula reading another sheet, and grey AVK's own value. Tabs match: ink for guidance,
saffron for answers (Control, Annual, Checks), blue for inputs, teal for the projection and
grey for AVK's values.

Numbers are formatted from AVK's own values, so a new column needs no list: rates as
percentages, factors and survivors to six decimals, money to two, counts whole. A dash is an
exact zero and brackets are negative. A format never changes a value: every cell keeps the
full double. Readable names are there to be read; cite the AVK name beside them.

## How to audit

1. Choose a policy on Control.
2. Read the verdict on Control, or the top line of Checks: it passes only if every column agrees with AVK in every
   month. A failing column names its first failing month.
3. Follow any number with Formulas > Trace Precedents back to the inputs.
4. Compare a projection sheet with its AVK sheet, cell for cell.
5. For a post-run audit, write the replica with `--run-output` pointing at the run's output
   folder: Checks then confirms that the seriatim results the run wrote equal AVK's results
   for every testbed policy, and the ReadMe records the file's SHA-256. Compare the ReadMe's
   provenance (configuration SHA-256, input
   fingerprints, kernel identity) with the run's `run_record.json`
   ([audit trail](audit-trail.md)): equal hashes mean the same inputs and the same compiled
   formulas.

Changing an input shows its effect; Checks then fails, because it compares with AVK's
values for the inputs as supplied.

## The check rule

Each check is error divided by tolerance, and passes at 1 or below:

    |Excel - AVK| <= RelTol x |AVK| + ScaleTol x scale

RelTol is 1e-9 and ScaleTol 1e-12 by default (editable on Checks). A column's scale is the
largest absolute AVK value of the column and of the columns its formula reads, for the
selected policy: the rounding left in a difference is relative to what was subtracted, so a
reconciliation column that AVK computes as 1e-10 is judged against the amounts it
reconciles. AVK scales keeps every column's scale for every testbed policy, so a column
is judged against the amounts it reconciles even when the reference budget leaves those
amounts' values unstored. Where AVK's value is an infinity or NaN, Excel shows an error such as `#DIV/0!`;
the check accepts that pairing only.

Excel and AVK both compute in IEEE double precision and in the same order of evaluation;
they differ only in the last bits of `EXP`, `LN` and `POWER`, in Excel setting a nearly
cancelling sum to zero, and in `fma`, which AVK rounds once and Excel twice. Across every
built-in product the largest difference found in Excel is below 0.005 of the tolerance.

## Verification

`--verify excel` (Windows with Microsoft Excel) opens the workbook in Excel, selects each
testbed policy, recalculates and reads the Checks sheet. `--verify offline` needs no Excel:
AVK recalculates the workbook's formulas itself and compares every column of every testbed
policy with the kernel. The command exits with status 1 if any check fails.

From Python:

```python
from avk.api import replicate

done = replicate(
    "demo/valuation.json",
    policies=["DEMO3", "DEMO17"],
    output="term-replica.xlsx",
    verify="offline",
)
print(done.verification.to_markdown())
```

## Size

The projection holds one formula per column and month (about 56,000 for TERM, 1.3 million
for UNIT_LINKED). AVK's values for the testbed are stored for every column while they fit a
budget of 6 million cells (`--reference auto`); beyond that only the columns AVK's output
files report are stored (`outputs`) and the other columns are checked through them, while
`--verify offline` still checks every column outside Excel.

## What the workbook takes as given

The workbook recalculates AVK's projection kernel. These steps happen before or after it and
appear as values, with their sources: data preparation (the Testbed shows the policy record
and the prepared model point), assumption loading (tables as loaded; curves as the monthly
schedules built from their annual tables), scenario generation (the chosen path), output
writing and book totals, IFRS 17 measurement and the stress capital run type.

## Keeping it current

The translation lives in `avk.model.emit.excel`, beside the Numba emitter, and covers every
construct of AVK's formula language. Tests fail when a product's formula cannot be
translated or exceeds Excel's limits, when a new formula construct is added without a
translation, and when an offline recalculation of a generated workbook stops agreeing with
the kernel. Regenerate a workbook after any change to AVK: its ReadMe records the kernel
identity it was generated from.
