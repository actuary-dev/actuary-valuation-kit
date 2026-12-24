# How to run analyses
See [nested analysis keys](reference/analysis-settings.md) for case, stress and IFRS settings.
Start in the package directory after installation. Generate a public book once
with the README command. For the protection products the generated files are
`valuation.json`, `cases.json`, `capital.json`, `measurement.json` and
`rollforward.json`. Each writes to a separate subfolder under `output`.

## Command line
See [input diagnostics](diagnostics.md) for check warnings and JSON output.
On Linux replace `BOOK` below with your generated folder; on Windows use
a quoted path such as `"$HOME/avk-work/demo-term/cases.json"`.

```sh
uv run avk check BOOK/cases.json
uv run avk run BOOK/cases.json
uv run avk run BOOK/capital.json
uv run avk run BOOK/measurement.json
uv run avk run BOOK/rollforward.json
uv run avk compile TERM --explain
```

A case has `Name`, optional `Shocks`, optional `Overrides`.
Set `Inputs.Tables` to the table list and define sensitivity cases under `Cases`.
The generated case multiplies mortality by 1.15. Overrides can select tables,
product parameters, curves, valuation date and policy data; read the complete
[override contract](../src/avk/runs/overrides.py) before composing them.
Cases use the same validated projection as the base. Expense shocks affect
expense schedules and exclude commission.

Stress capital uses `Run_Type: StressCapital` and `Stress_Set`, with `Cases`,
`Correlation` and `Settings`. Settings include `Aggregation` (`policy` or
`portfolio`), `Cost_of_Capital_Rate`, `Discount_Curve` and optional
`Diversification_Floor`, `Operational_Risk`, `Cost_Loading`.
Lapse up/down/mass-lapse risks combine into a single lapse risk.
See the [capital notebook](../notebooks/capital.ipynb) for worked results.
[Life](../src/avk/presets/solvency_ii_life.yaml) and
[rider](../src/avk/presets/solvency_ii_riders.yaml) presets retain their
calibration citations; review suitability before using any preset.

The UNIT_LINKED demo writes `valuation.json`, `capital.json`, `measurement.json`
and `rollforward.json`. Its capital preset includes equity and interest stresses
and measures own-funds losses on the general fund.
See the [unit-linked product guide](products/unit-linked.md).

For the GMM products, IFRS 17 uses `Run_Type: IFRS17` and an `IFRS17` block:
`Reporting_Months` (1..120), `Locked_In_Curves`, `Current_Curve`,
`Profitability_Field`, `RA_Method` and signed `RI_RA_Ratio`.
Optional `Portfolio_Field` and `Cohort_Field` select existing policy columns.
For `RA_Method: ratio`, supply nonnegative `RA_Ratio`; for
`cost_of_capital`, supply `Stress_Set` instead.
The demo uses 0.08 direct RA ratio and -0.05 held RA ratio.
`Roll_Forward` requires `Opening` (date and policy-data overrides) and
`Opening_Balances` (logical table). Additional cases are excluded in a
roll-forward. The generated example moves from 2025-12-31 to 2026-06-30.
See [the bridge notebook](../notebooks/rollforward.ipynb).

UNIT_LINKED uses the VFA under the same `IFRS17` run type. Set
`Current_Curve: reference_forward` and use the groups declared in the policy data.
The generated six-month roll-forward supplies both the opening policy and
fund holdings tables. See the [VFA settings](products/unit-linked.md#ifrs-17-measurement-and-recognition).

## Run-file versions

A file without `Version` is a version 1 (0.1) run file and runs unchanged.
`avk config migrate FILE --out NEW --dry-run` shows the version 2 spellings;
without `--dry-run` it writes them to `NEW` and verifies the settings. See
[run files](run-files.md) for the key table and how relative paths resolve.

## Economic scenarios

Generate seeded paths, export them to Parquet, or build deterministic
illustration and shock paths with `avk scenarios`. See the worked TERM
example and the settings and file layouts in [economic scenarios](scenarios.md).
For weighted summaries, the risk-neutral PV comparison and dynamic lapse, see
[stochastic UNIT_LINKED valuation](unit-linked-stochastic.md).

## Python API
This complete script runs an invented book and prints the files written:

```python
from pathlib import Path
from tempfile import mkdtemp

from avk.api import check, run
from avk.demo.generate import generate

folder = Path(mkdtemp(prefix="avk-api-"))
config = generate(folder, "TERM", 10000, 209)
check(config)
result = run(config)
for path in result.files:
    print(path)
```

`run` also accepts a `RunConfig`, an output override, progress callback and
diagnostics folder. Use diagnostics only for small books: every policy-month
column can be large. A `AvkError` identifies a checked input/configuration,
formula, kernel or output error. Preserve the logs when reporting a failure.

## Change table storage or product
Generate with `--product ACCIDENTAL_DEATH_RIDER`, `CRITICAL_ILLNESS_RIDER`,
`DISABILITY_RIDER` or `CREDIT_LIFE` for another public book.
CSV and Parquet policy files use the same field contract;
see [Parquet policies](inputs/parquet-policies.md). Policy numbers (`Policy Number`,
or `Policy ID` for credit life) are identifiers: a CSV book keeps them exactly as
written, so `0001` and `1` are two policies and outputs report `0001`.
TERM and rider `Policy Term (Years)` and `Premium Payment Term` are whole numbers
of years; a fractional term such as 2.75 is rejected, never shortened.
Use [public formats](inputs/public-formats.md) for table columns and units.
Do not replace absent assumptions with zeros. Use the demo generator for a
complete invented starting point and replace only reviewed inputs.
