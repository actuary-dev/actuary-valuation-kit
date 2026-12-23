
# Economic scenarios

A valuation uses the product's declared monthly economic variables. When
`Inputs.Scenarios` is absent, `DeterministicCurveESG` converts the selected
annual-effective curves to monthly-effective rates and applies the product's
timing rules. The deterministic generator takes no settings.

For a stochastic valuation, select `MultiAssetLognormalESG` or
`HullWhiteRatesESG` in the run file or supply a Parquet file. Stochastic and supplied valuations write a leading
`Scenario` column in their reporting tables. Use a single-product Valuation
configuration without Cases for these runs.

## Multi-asset model

The generator builds the same baseline paths as `DeterministicCurveESG`.
Variables listed in `Assets` get correlated lognormal returns. The other
variables, month zero and months outside each variable's declared placement
retain their baseline values. A 0% rate in a placed month can still vary.

For an active month, the monthly return is
`expm1(log1p(mu) - sigma²/2 + sigma * Z)`, where `sigma` is annual volatility
divided by `sqrt(12)`. The correlated standard normal shocks `Z` are independent
across months. Their contemporaneous correlations come from the supplied matrix.
The expected gross return is `1 + mu`.

- `real_world` uses each asset's own baseline monthly return for `mu`.
- `risk_neutral` uses the deterministic `Risk_Free` monthly rate for `mu`.
  When the asset compounds over the same months as the discount curve, its
  expected discounted index is one.

The settings belong under `Inputs.Scenarios.Settings`. CSV paths are relative
to the run file unless absolute.

| Setting | Value |
|---|---|
| `Scenarios` | Positive integer. |
| `Seed` | Nonnegative integer. |
| `Measure` | `real_world` or `risk_neutral`. |
| `Assets` | CSV with exactly `variable,volatility`. Each asset must be a distinct declared variable. Volatility is an annual fraction, finite and nonnegative. |
| `Correlations` | CSV with `risk,other,value` and every ordered pair of asset variables, including the diagonal. The matrix must be symmetric, have a unit diagonal and be positive semidefinite. Singular matrices are supported. |
| `Risk_Free` | Required for `risk_neutral`. Names a declared variable outside `Assets`. Omit this setting for `real_world`. |
| `Antithetic` | Optional Boolean, defaults to `false`. With `true`, the count must be even. Consecutive scenarios share a random stream and use opposite shocks. Each pair counts as one independent simulation unit for standard errors. |

The generator uses PCG64 with NumPy child seed sequences. Increasing the path
count preserves the existing paths when the seed and other settings are held
fixed. Paths have equal weights. A generated file's `Seed` is an unsigned
64-bit token derived from each child sequence, shared within an antithetic
pair. Use the run's original `Seed` setting and model inputs to reproduce a set.

## TERM example

Generate an invented book.

```sh
uv run avk demo generate demo-term --product TERM --count 50 --seed 209
```

Save `demo-term/assets.csv` with the annual volatility of `roi`.

```csv
variable,volatility
roi,0.02
```

Save `demo-term/correlations.csv` with its one-variable correlation matrix.

```csv
risk,other,value
roi,roi,1
```

Add this `Scenarios` entry inside the existing `Inputs` object in
`demo-term/valuation.json`.

```json
{
  "Scenarios": {
    "Source": "generator",
    "Generator": "MultiAssetLognormalESG",
    "Settings": {
      "Scenarios": 4,
      "Seed": 209,
      "Measure": "real_world",
      "Assets": "assets.csv",
      "Correlations": "correlations.csv"
    }
  }
}
```

Run the valuation directly or export the same four paths to reuse.

```sh
uv run avk run demo-term/valuation.json
uv run avk scenarios generate demo-term/valuation.json demo-term/paths.parquet
```

To run again using the file, replace the `Scenarios` entry and rerun the valuation.

```json
{
  "Scenarios": {
    "Source": "parquet",
    "Path": "paths.parquet",
    "Settings": {"Measure": "real_world"}
  }
}
```

## Hull-White interest-rate model

`HullWhiteRatesESG` generates interest-rate paths from one Hull-White short-rate
factor fitted exactly to the product's own curves. Use it for market-consistent
(`risk_neutral`) valuation, or with a market price of risk (`real_world`) for
forecasts and stress tests. It takes these `Inputs.Scenarios.Settings`.

| Setting | Value |
|---|---|
| `Scenarios` | Positive integer: the number of paths. |
| `First_Scenario` | Optional positive integer, default 1. Paths are numbered `First_Scenario` onwards. |
| `Seed` | Nonnegative integer. |
| `Measure` | `risk_neutral` or `real_world`. There is no default. |
| `Mean_Reversion` | Annual mean-reversion speed `a`, finite and nonnegative. Zero gives the Ho-Lee model. |
| `Volatility` | Annual short-rate volatility `sigma` in absolute terms (0.01 is 100 basis points), finite and nonnegative. |
| `Market_Price_Of_Risk` | Required for `real_world` and rejected for `risk_neutral`. A finite number `lambda`. |
| `Reference` | Optional, default `reference_forward`. The declared variable whose curve the model is fitted to and whose rates form the numeraire. It must use one-month lag timing. |
| `Variables` | Optional list of the declared variables the factor drives. It must include `Reference`. The default drives each of `roi`, `vroi`, `reference_forward` and `ifrs_current` that the product declares. |

### Market basis

Time `t` is measured in years from the valuation date. Curve month `j` covers
months `j` to `j + 1` after that date.

- **Initial curve and interpolation.** The `Reference` curve gives one annual
  effective rate `R` per curve year. The instantaneous forward rate is
  `f = log(1 + R)` throughout that year. Its monthly rate
  `(1 + R) ** (1 / 12) - 1` is the deterministic generator's rate, so both
  generators start from the same discount factors.
- **Short rate.** `r(t) = f(t) + c(t) + z(t)`, where
  `c(t) = sigma**2 * (1 - exp(-a * t))**2 / (2 * a**2)` and `z` follows
  `dz = (mu - a * z) dt + sigma dW` from `z(0) = 0`. Under `risk_neutral`,
  `mu = 0`. Under `real_world`, `mu = -lambda * sigma`. A positive `lambda`
  lowers expected rates, so bonds earn more than the bank account.
- **Monthly step and compounding.** For each curve month `j`, `Y(j)` is the
  integral of `c + z` over that month. A driven variable with deterministic
  monthly rate `d(j)` from its own curve becomes
  `(1 + d(j)) * exp(Y(j)) - 1`. Rates compound continuously within a month and
  are reported as monthly-effective rates.
- **Spreads.** Every driven variable moves with the same factor, so each keeps
  its deterministic spread over the `Reference` curve.
- **Numeraire and discounting.** The numeraire is the bank account that earns
  the `Reference` variable's monthly rates. With one-month lag timing, the rate
  for projection month `t` covers months `t - 1` to `t`. The pathwise discount
  factor to the end of month `t` is the product of `1 / (1 + rate)` over months
  1 to `t`. This is the discounting the market-consistent present values use
  for `reference_forward`. Under `risk_neutral`, its expected value is the
  curve's discount factor `(1 + R)` compounded to month `t`.
- **Negative rates.** Negative rates are valid. Each generated rate must be
  finite and above the variable's lower bound (−1 for the built-in variables,
  so every discount denominator `1 + rate` is positive). The generator rejects a
  path that breaks this rule and names the variable, scenario and month.

### Variable mapping

| Variable | Source curve | Driven by default | Timing |
|---|---|---|---|
| `reference_forward` | Reference forward rates | yes: the numeraire | one-month lag |
| `roi` | Expected return on investments | yes, keeping its spread | one-month lag |
| `vroi` | Valuation rate of interest | yes, keeping its spread | one-month lag |
| `ifrs_current` | IFRS 17 current rates | yes, keeping its spread | the product's fiscal lag |
| `ifrs_locked_in` | IFRS 17 locked-in rates | no: fixed at initial recognition | fiscal lead |
| `ifrs_reference_forward` | IFRS 17 reference forward rates | no: indexed by policy month | unshifted |

The product's timing rule places each generated curve month on projection
months, exactly as for the deterministic curves. A driven rate must appear at
least one month after the curve month it covers, so no path uses a future rate.
The generator therefore rejects `fiscal_lead` and unshifted variables in
`Variables`, and the two locked-in bases always keep their deterministic curves.
Other declared variables, such as UNIT_LINKED asset returns, also keep their
deterministic baseline.

### Accuracy and reproducibility

The factor at the month ends and its monthly integrals are sampled exactly from
their joint normal distribution. The monthly step adds no discretisation bias:
the variance of the summed integrals equals the continuous-time value, so the
mean discount factor differs from the curve's only by Monte Carlo error. The
tests check that bias separately, and compare the mean of 2,000 paths with the
curve at 1, 5, 10, 20 and 30 years against a predeclared interval of four
standard errors.

Path `k` uses PCG64 seeded with
`numpy.random.SeedSequence(Seed, spawn_key=(k,))` and draws two standard
normals per curve month in month order. A path depends only on the settings,
the curves and its number. Generating paths 257 to 259 with `First_Scenario:
257, Scenarios: 3` reproduces those paths of a larger set exactly. A run
checks every path before projecting, keeps none of them, and generates each
path tile when it projects it, so the files are the same for any tile size. Generated
paths have equal weights, the `Seed` setting in each `Seed` cell, and the
measure label. Zero volatility reproduces the deterministic rates of all six
variables exactly.

### A small reproducible run

Generate the invented TERM book from the multi-asset example.

```sh
uv run avk demo generate demo-term --product TERM --count 50 --seed 209
```

Add this `Scenarios` entry inside `Inputs` in `demo-term/valuation.json`, and
this `Scenario_Summary` at the top level.

```json
{
  "Scenarios": {
    "Source": "generator",
    "Generator": "HullWhiteRatesESG",
    "Settings": {
      "Scenarios": 200,
      "Seed": 2026,
      "Measure": "risk_neutral",
      "Mean_Reversion": 0.05,
      "Volatility": 0.01
    }
  }
}
```

```json
{"Scenario_Summary": {"Percentiles": [0.5, 0.995], "CTE_Levels": [0.9], "Tail": "upper"}}
```

Export the paths and run the valuation.

```sh
uv run avk scenarios generate demo-term/valuation.json demo-term/rates.parquet
uv run avk run demo-term/valuation.json
```

Check the market basis from the exported file. The demo reference curve is a
flat 3.8%, so its discount factor at `T` years is `1.038 ** -T`.

```python
import polars as pl

paths = pl.read_parquet("demo-term/rates.parquet").sort("Scenario", "Month")
factors = paths.with_columns(
    (1 / (1 + pl.col("reference_forward"))).cum_prod().over("Scenario").alias("discount")
)
rows = []
for years in (1, 5, 10, 20, 30):
    at = factors.filter(pl.col("Month") == 12 * years)["discount"]
    rows.append(
        {
            "Years": years,
            "Curve": 1.038**-years,
            "Mean": at.mean(),
            "Std_Error": at.std() / at.len() ** 0.5,
        }
    )
print(pl.DataFrame(rows).with_columns(Z=(pl.col("Mean") - pl.col("Curve")) / pl.col("Std_Error")))
```

| Years | Curve | Mean | Std_Error | Z |
|---:|---:|---:|---:|---:|
| 1 | 0.963391 | 0.963227 | 0.000395 | -0.42 |
| 5 | 0.829876 | 0.829043 | 0.003114 | -0.27 |
| 10 | 0.688694 | 0.685542 | 0.006692 | -0.47 |
| 20 | 0.474300 | 0.476825 | 0.012144 | 0.21 |
| 30 | 0.326648 | 0.334836 | 0.014634 | 0.56 |

Each mean lies well within four standard errors of the curve. The run writes
`TERM_Base_scenario_summary.csv`. At step 0 it reports the following for the
market-consistent values.

| Output_Column | Mean | P_0.5 | P_0.995 | CTE_0.9 |
|---|---:|---:|---:|---:|
| `MCEV_BEL_BE` | 209,061.85 | 209,187.85 | 227,391.15 | 221,024.81 |
| `MCEV_PVFP_BE` | 164,740.74 | 164,840.02 | 179,184.22 | 174,167.55 |

Without `Scenarios`, the deterministic run gives a PVFP of 164,954.10 and a
BEL of 209,332.62. TERM cashflows do not depend on interest rates, so each
risk-neutral mean matches its deterministic value up to sampling error. The
last digits can vary between platforms.

## Supplied Parquet format

Each row holds integer `Scenario`, integer `Seed`, integer `Month` and one
monthly-effective rate column per declared variable. Include every month from
zero to `Projection_Term * 12 - 1`, once per scenario, with a constant seed.
Each rate is a finite number greater than -1, because the model applies it as
`1 + rate`; negative rates above -1 are valid. Booleans, text and missing values
are rejected. Check and run both reject an invalid value before projection and
name the file, variable, scenario and month.
An optional numeric `Weight` column supplies the scenario probability. Repeat
it for every month in the path, use finite values between zero and one, and
make the per-scenario weights sum to one. AVK assumes equal weights if the
column is omitted. It reads rows in scenario-number and month order. Set
`Measure` in the receiving run file to match the measure used to build the paths.
Optional Parquet metadata `avk.paths_per_unit` gives the number of consecutive paths
in each independent simulation unit, in scenario-number order. Use `"1"` for
independent paths or `"2"` for antithetic pairs. The Parquet writer adds this
metadata when the units are known and form consecutive blocks of equal size.
For a file whose writer cannot add metadata, set `Paths_Per_Unit` next to
`Measure` in `Settings`. It must be a positive integer that divides the path count.
If both declarations appear, they must agree. If neither appears, the sampling design
is unstated, and a guarantee cost is reported without a standard error. Leave it
unstated for a file that mixes a central or chosen path with sampled ones.

Optional Parquet metadata `avk.central_id` names a central scenario by its ID
as text. Set it to an ID present in the file. Optional metadata `avk.measure`
records the measure the paths were built under. `avk scenarios` writes it for
every file. A file labelled `risk_neutral` or `real_world` is read only under
that `Measure`. A `deterministic` or unlabelled file can be read under any
measure. Weights are checked against a declared tolerance: they must sum to one
within 1e-12. Zero weights are allowed; such a path is projected but takes no
part in the statistics.

`avk scenarios generate RUN_FILE OUTPUT.parquet` uses the run's generator,
defaulting to the deterministic curves. A deterministic export has scenario
number 1 and seed 0. To consume a deterministic file as a single-path
scenario valuation, use `Settings: {"Measure": "real_world"}`.

## Many paths: memory, disk and aggregate-only runs

A multi-path Valuation projects its paths in consecutive tiles and writes each
tile's rows before it starts the next, so the memory it holds depends on the
tile rather than on the number of paths. Within a tile, each path's policy
totals are added in a fixed order of 1,024-policy blocks, so the files are
byte-for-byte the same whatever the tile size, thread count or `Batch_Size`.
The per-policy-month file (`Output_seriatim_cf_flag: 1`) lists every row of
the first path, then every row of the second, at any batch size; the rows of a
tile's later paths wait in one temporary file until the earlier paths are
written. AVK reads a supplied scenario file in ranges of paths rather than as
one table, and generates `HullWhiteRatesESG` paths one tile at a time.

The optional `Output_Request` block states what the run may materialise:

```json
{
  "Output_seriatim_cf_flag": 0,
  "Output_Request": {
    "Aggregate_Only": true,
    "Memory_Budget_MiB": 2048,
    "Disk_Budget_MiB": 0
  }
}
```

| Key | Effect |
|---|---|
| `Aggregate_Only` | Writes the aggregate file and any `Scenario_Summary`, but no per-policy file or product supplement. The run allocates no per-policy values and no temporary file. It needs `Output_seriatim_cf_flag: 0`. Default `false`. |
| `Memory_Budget_MiB` | Sizes the path tiles to fit, and stops the run before projecting when even one path does not fit. |
| `Disk_Budget_MiB` | Bounds the temporary file of the per-policy-month rows and the per-policy values a Parquet policy book spills to disk; tiles shrink to fit, and the run stops before projecting when they cannot. |

The check compares an estimate with the budget, not a measurement. It counts
the arrays held for paths and policies, the path values kept for a scenario
summary, and a fixed allowance for the interpreter, compiled model and
tables. Without a budget the run never stops here, and a tile holds about
1 GiB of working arrays. Products whose reports read every path at once, and
runs with diagnostics, project all paths in one tile. `Output_Request` applies
to Valuation and Sensitivities runs.

## A seeded stochastic run and its loss report

This run values an invented TERM book of 5,000 policies on 1,000 risk-neutral
Hull-White paths and reports the weighted mean, value at risk and expected
shortfall of one loss measure. It writes only aggregate files. On a shared
16-thread laptop it took about three and a half minutes.

```sh
uv run avk demo generate rates-term --product TERM --count 5000 --seed 209
```

Add the `Scenarios` entry inside `Inputs` in `rates-term/valuation.json`, and
the other two blocks at the top level.

```json
{
  "Scenarios": {
    "Source": "generator",
    "Generator": "HullWhiteRatesESG",
    "Settings": {
      "Scenarios": 1000,
      "Seed": 2026,
      "Measure": "risk_neutral",
      "Mean_Reversion": 0.05,
      "Volatility": 0.01
    }
  }
}
```

```json
{
  "Scenario_Summary": {"Percentiles": [0.5, 0.995], "CTE_Levels": [0.995], "Tail": "upper"},
  "Output_Request": {"Aggregate_Only": true, "Memory_Budget_MiB": 1024}
}
```

```sh
uv run avk run rates-term/valuation.json
```

The run notes `Projected 1000 paths in 3 path tiles of up to 418 paths` and
writes `TERM_Base_aggregate_output.csv` and `TERM_Base_scenario_summary.csv`.
The loss measure is the best-estimate liability at the valuation date,
`MCEV_BEL_BE` at step 0: liability positive, so a larger value is a loss. Read
its row from the summary.

```python
import polars as pl

summary = pl.read_csv("rates-term/output/valuation/TERM_Base_scenario_summary.csv")
print(summary.filter((pl.col("Projection_Step") == 0) & (pl.col("Output_Column") == "MCEV_BEL_BE")))
```

| Statistic | Column | Value |
|---|---|---:|
| Weighted mean | `Mean` | 20,685,291 |
| Median | `P_0.5` | 20,688,657 |
| Value at risk, 99.5% | `P_0.995` | 22,083,777 |
| Expected shortfall, 99.5% | `CTE_0.995` | 22,327,092 |

The paths have equal weights of 0.001, so the 99.5% value at risk is the 995th
smallest BEL and the expected shortfall is the mean of the five largest. The
deterministic run (remove `Scenarios`, `Scenario_Summary` and
`Output_Request`) gives a BEL of 20,705,190. TERM cashflows do not depend on
interest rates, so the risk-neutral mean differs from it only by sampling
error, about 1.1 standard errors here. The tail reflects discounting alone. The
last digits can vary between platforms; the same platform reproduces the files
exactly, whatever the tile size.

## Deterministic scenario library

`avk scenarios library RUN_FILE LIBRARY.json OUTPUT_FOLDER` starts each entry
from the product's deterministic curves and applies its operations in the
listed order. It writes one `<Name>.parquet` file per entry with scenario
number 1 and seed 0. Use letters, digits, underscores and hyphens in names,
with a distinct filename per entry.

| Operation | Fields and effect |
|---|---|
| `flat` | `Variables`, `Annual`. Sets the rate to the monthly equivalent of the given annual-effective rate. |
| `shift` | `Variables`, `Annual_Change`. Converts the rate to annual-effective space, adds the change and converts back. The resulting annual rate must exceed −100%. |
| `shock` | `Variables`, `Month`, `Factor`. Multiplies that month's gross return by a positive factor. A factor of `0.7` multiplies the existing gross return by 70%. |
| `custom` | `Path`. Reads a CSV with `Month` and one or more variable columns containing monthly-effective rates. Supply all months including zero. Relative paths are resolved from the library JSON file. |

`flat` and `shift` operate from month 1 on the product's placed months, including
any placed 0% rates. `shock` and `custom` can explicitly change month zero or a
month outside the curve placement.

Save this as `demo-term/library.json` for two illustration paths and a one-off fall.

```json
[
  {"Name": "illustration_4", "Operations": [
    {"Op": "flat", "Variables": ["roi"], "Annual": 0.04}
  ]},
  {"Name": "illustration_8", "Operations": [
    {"Op": "flat", "Variables": ["roi"], "Annual": 0.08}
  ]},
  {"Name": "fall_after_one_year", "Operations": [
    {"Op": "shock", "Variables": ["roi"], "Month": 13, "Factor": 0.7}
  ]}
]
```

```sh
uv run avk scenarios library demo-term/valuation.json demo-term/library.json demo-term/library
```

## Scenario summaries and UNIT_LINKED

The UNIT_LINKED design declares `roi`, `vroi`, `reference_forward` and ten
monthly-effective asset returns: `ret_eq_large`, `ret_eq_mid`, `ret_eq_small`,
`ret_eq_global`, `ret_gov_long`, `ret_gov_short`, `ret_corp_bond`,
`ret_money_market`, `ret_gold` and `ret_real_assets`. The deterministic baseline
reads the return columns from `ul_asset_returns` with a one-month lag. For a
risk-neutral set, use the chosen risk-free variable (such as
`reference_forward`) as `Risk_Free`, and list the asset returns to vary in
`Assets`. A supplied file includes all declared variables, including the ones
left deterministic. The worked tutorial shows how to add the optional
`Scenario_Summary` block to a multi-path Valuation, compare present values, and
enable dynamic lapse. [Stochastic UNIT_LINKED valuation](unit-linked-stochastic.md)

## Weighted scenario statistics

`Scenario_Summary` reports these statistics for each output column and step.
Paths with zero weight are ignored. Sort the positive-weight values
`x(1) <= ... <= x(n)` with weights `w(k)` and cumulative weights `F(k)`.

- `Mean` is `sum(w(k) * x(k))`.
- `P_a` is the smallest `x(k)` with `F(k) >= a`, the inverse of the cumulative
  distribution (value at risk at level `a` for losses). A cumulative weight
  within 1e-12 below `a` counts as reaching it, so weights such as 0.7 and 0.1
  reach the level 0.8 despite binary rounding.
- `CTE_a` with `Tail: upper` averages the highest `1 - a` probability mass
  (expected shortfall). A path that straddles the boundary contributes only the
  part of its weight inside the tail. `Tail: lower` averages the lowest
  `1 - a` mass instead. `CTE_0` is the mean.

For losses `[0, 20, 100]` with weights `[0.5, 0.25, 0.25]`, the mean is 30,
`P_0.75` is 20 and the upper `CTE_0.75` is 100. For losses `[0, 10, 50]` with
weights `[0.6, 0.3, 0.1]`, the upper `CTE_0.8` is 30: the top 20% holds 50
with weight 0.1 and 10 with the remaining 0.1. Quantiles and tail averages do
not depend on the order of the paths, and tied values give the same result in
any order. Statistics reject empty input, negative or non-finite weights,
weights that do not sum to one and levels outside their range.
