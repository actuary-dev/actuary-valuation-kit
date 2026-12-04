# Participating oracle phase log

## Workspace

- Branch `par/po-oracle` in the assigned standalone clone.
- The supplied phase prompt is the implementation plan. Work is inline.
- The launcher lives in the parent directory. Checks use its workspace-local environment settings in PowerShell.

## Oracle implementation

- Added the synthetic checks first. The first run stopped at collection because the oracle did not yet exist. The completed projection passes all five checks, including all three initial statuses.
- The public API takes data classes and exposes elapsed-month lists by calculation. The default horizon is the remaining term. An explicit observation horizon reproduces the workbook's rows after maturity.
- Reproduce workbook timing for active and paid-up benefits, valuation floors, risk-adjustment run-off and both MCEV builds. The isolated paths and offline-stress figures are explicit inputs or projections.
- The workbook contains blank formula caches in at least the first inspected projection columns. Excel COM activation failed with Windows error 80070520.


## Monthly reconciliation

- The original XLSX has no cached formula results, including on all 14 projection sheets. Computer Use was denied permission to launch desktop Excel, and Excel COM could not activate in this session. A private formula evaluator now recalculates directly from the original OOXML. The runner also accepts a copy carrying native calculated caches.
- The projection compares all 450 mapped columns over all 361 grid rows. The first comparison caught a valuation-date service-count convention. The three cashflow sheets print one service life at month zero even though no cashflow or coverage unit is booked there. Corrected the oracle and verified all 162,450 monthly cells within the stated rules.
- All nine stressed liabilities, the eight scenario rows, and the selected policy's scenario TVOG matched. For the workbook reconciliation, the high-inflation-labelled path uses its investment change alone because the live expense formulas have no scenario-selector link. The public API accepts an explicit inflation addition path.
- The scenario guarantee and smoothing columns use the undiscounted maturity gap. The estate switch has no live worksheet dependency in this version. The oracle reports the switch's guarantee attribution in the scenario diagnostics and preserves the live fund roll-forward.
- The private runner takes the selected policy and scenario from the extracted controls. Its optional cached-workbook argument lets a later run use native Excel caches.



## Stored results investigation

- The live workbook uses the selected-policy stress snapshot to drive its non-hedgeable and non-financial run-offs. The reconciliation uses those published stress liabilities for the live valuation outputs and verifies every liability again with independent stressed projections.
- In the stored book, TVOG scales with sum assured. The stored value in force deducts the selected policy's unscaled TVOG as well as the policy's own TVOG. Both relationships hold across all 20 records. The live workbook formula has one TVOG deduction and reads one fixed value. The oracle retains the live formula and accepts an explicit snapshot TVOG for live-grid parity.
- The stored costs of residual non-hedgeable risk and risk adjustments differ from the current live formulas, including for the selected policy. The earlier run settings are unavailable. The reconciliation leaves these differences and their effects on recognition margins, IFRS 17 groups and embedded value visible.
- The supplied book macro reads a pass/fail scenario check when storing its cost-of-guarantee column. The stored column holds per-policy maturity guarantee costs, which reconcile independently.
- For the sensitivities, the terminal-scale change applies to both states. Equity reallocates against government securities. The discontinuance change moves active rates including the ultimate and holds the paid-up rate fixed. The reserving lapse grid adds signed percentage-point moves to the base margin.
- Dependency sync, both Ruff checks, mypy and import-linter passed. All 185 tracked files in `tests/saved` match the index byte for byte. The generated reference is current. Both builds passed, and archive inspection found zero private or cache paths. The default test suite is running.



## Project verification

| Check | Result |
|---|---|
| `uv sync --locked --extra ui --extra sql --dev` | Passed. 109 packages resolved, 92 checked. |
| `uv run ruff check .` | Passed. |
| `uv run ruff format --check .` | Passed. 306 files formatted. |
| `uv run mypy` | Passed. 153 source files. |
| `uv run lint-imports` | Passed. 14 contracts kept. |
| `uv run pytest` | Passed. 738 passed, 11 deselected in 33m 46s. Includes the five new self-checks. |
| `uv run python scripts/generate_reference.py --check` | Passed. Reference pages current. |
| `uv run python scripts/check_clean_install.py` | Passed. Installed the runtime-only wheel, checked the demo inputs and completed the TERM valuation. |
| `uv build` | Passed. The wheel and sdist exclude private files and local caches. |

The PO plan uses the default suite. The separate 100k suite is outside this phase. The final review is inline as requested.


## Final reconciliation

- `uv run python _private/reconcile.py` compared 162,450 monthly cells in 450 columns against the independently recalculated workbook. It passed every monthly comparison on the selected policy, central path and unstressed run, including the workbook's rows after maturity.
- The selected policy's summary, live bonus, live MCEV and IFRS 17 headline blocks matched. The 20 policy bonus results, eight scenarios, stress liabilities and capital figures, scenario TVOG, and 191 sensitivity comparisons matched.
- The comparison exited 1 with 139 differences among the 660 stored BookResults cells across eight columns. IFRS 17 group comparisons reported 75 differences among 272 cells, downstream from the stored recognition margins. The runner applies the stated comparison rules to every numeric column.
- The full table is in `_private/reconciliation.txt` and per-column differences are in `_private/reconciliation_columns.json`. `_private/workbook_basis.json` and `_private/names.json` provide the private inputs and field map.
- Open items are a comparison against a workbook copy with native formula caches and confirmation of the earlier risk-cost and risk-adjustment settings. The table preserves all differences with the stored book.


