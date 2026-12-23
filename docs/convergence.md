# Convergence of stochastic valuations

`avk convergence` reads aggregate output from a finished multi-path Valuation.
It reports how much sampling error remains in the mean, percentiles and
conditional tail expectations (CTEs) for the aggregate columns you select.
Use the run file and scenario inputs from the original valuation. AVK checks
those inputs and matches the selected step's aggregate rows to the scenario
ids, accepting any CSV row order.

Input checking still runs the source's usual validation. Hull–White validates
rates in ranges and exposes the header without retaining its paths. The
multi-asset generator builds its paths during input checking.

## A small demo

Generate an invented three-policy book.

```sh
avk demo generate demo-ul --product UNIVERSAL_LIFE --count 3 --seed 209
```

Add the following entry inside `Inputs` in `demo-ul/valuation.json`.

```json
{
  "Scenarios": {
    "Source": "generator",
    "Generator": "HullWhiteRatesESG",
    "Settings": {
      "Scenarios": 16,
      "Seed": 7,
      "Measure": "risk_neutral",
      "Mean_Reversion": 0.05,
      "Volatility": 0.03
    }
  }
}
```

```sh
avk run demo-ul/valuation.json --output demo-ul/results
avk convergence demo-ul/valuation.json demo-ul/results --measure MCEV_bel_BE --step 0 --percentile 0.5 --percentile 0.75 --cte 0.9
```

The command writes three files under `demo-ul/results/convergence`. Use
`--output` to choose another folder. AVK refuses destinations that resolve to an input file.
Repeat `--measure` for other aggregate
columns. When omitted, `--step` uses the product's headline step. A multi-path
run has no cases, so the report reads its base results. Without explicit levels the command
reports the 5th, 50th and 95th percentiles and upper CTE at level 0.95.

## Read the panel

`convergence.csv` reports estimates for the first 2, 4, 8 and successive powers of
two independent units in scenario id order, plus the full set. Each antithetic
pair counts as one unit. Compare the estimates and interval widths across rows
for the same column and statistic. The full-set estimates use the same
calculations as `Scenario_Summary` at matching levels and tail direction.
With unequal weights or an unstated sampling design, the panel gives only
full-set estimates and explains the missing intervals. A missing or non-finite
value on a positive-weight path leaves that measure's affected estimates blank.

- **Mean.** Average the values within each unit. The standard error is the
  sample standard deviation of those unit averages divided by the square root
  of the unit count. AVK requires equally sized units for this calculation.
- **Percentile `P_a`.** This is the first ordered value where the cumulative
  probability reaches `a`. For its Woodruff interval, average the indicators
  `x <= P_a` within each unit and compute their standard error `s` as for the
  mean. Read the sample quantiles at `a - z*s` and `a + z*s`. A lower level
  at or below zero or an upper level at or above one leaves that bound blank,
  with a reason in the panel. Both bounds are blank when the units show no
  variation in the indicator. That is so when the percentile is the largest path,
  as `P_0.95` is with fewer than 20 paths. The percentile's standard error column
  is blank.
- **`CTE_a`.** Average the largest `1 - a` of the probability mass in the
  upper tail, taking only the fraction of the boundary path that belongs to
  the tail. Compute the standard error as for the mean, using the path
  influence values `q + max(x - q, 0) / (1 - a)`, where `q = P_a`.
  For `--tail lower`, apply the upper-tail calculation to the negated values
  and reverse the sign of the estimate. At level zero CTE is the mean. The
  error is blank when fewer than two units lie beyond `q`, because a tail of one
  draw says nothing about its own spread. A tail of a few units still gives a
  rough error only: read `Tail_Units` beside it.

For Mean and CTE, the bounds are the estimate plus or minus `z` times the
standard error. The two-sided normal critical value `z` comes from
`--confidence` (0.95 by default). These large-sample intervals are approximate,
particularly with few units, a sparse tail or many tied values. The rows are
pointwise intervals for their individual statistics and prefixes. The 16-path
demo is small enough that some percentile and tail intervals will be blank.

## Read efficiency and identity

`efficiency.csv` uses the full set. `Effective_Independent_Paths` divides the
sample variance across positive-weight path values by the squared standard
error of the mean. The result is the number of independent paths that would
give the same precision at that path variance. It can exceed the path count
when antithetic pairing helps, and fall below it when pairing hurts. It is
blank when the standard error is zero or unavailable.

For each requested CTE, the report counts the units contributing positive
probability to the tail and gives the largest single path's share of that
probability. A path exactly at the tail boundary contributes no probability when its
apparent share comes from rounding. For 35 equally weighted paths, the upper 0.60 CTE
uses 14 paths. A large share or a small unit count indicates reliance on few
draws. At a tie the path allocation follows the summary's value and weight
ordering, with equal-weight ties resolved in scenario set order from the
chosen tail endpoint. For unequal path weights, `Weight_Effective_Paths` is
`1 / sum(w**2)`, a measure of weight concentration only.

`scenario_identity.json` records the source or generator, version when
recorded, probability measure, path and unit counts, seed information and
calibration provenance. The provenance includes the recorded curve and
scenario input digests. File settings retain the file names and omit directory
paths. Supplied scenario files can leave the root seed and stream design
unknown. `Scenario_Set` in the CSV files is the SHA-256 of the ordered ids,
weights in hexadecimal float notation, units and seeds. Compare the settings
and calibration digests as well as the hash when comparing two panels.

Convergence measures sampling error conditional on the run's model and
calibration. Calibration, discretisation and other model errors are outside
the interval estimates.
