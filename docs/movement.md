# Explaining the movement between two valuations

The liability was one figure at the last valuation and is another now. `avk movement` walks
from the first to the second in a disclosed order: time, policies, assumptions, economics. It
reproduces both ends and shows whatever is left over.

```sh
avk movement opening.json closing.json --measure MCEV_BEL_BE --interactions
```

Both files are Valuation run files of the same product, each with its own valuation date,
policy file and assumption tables. The same analysis is `avk.api.explain_movement`. It covers
TERM and [products made from it](extending.md), with their added reserving basis if they have one;
other products are refused.

| Option | Meaning | Default |
|---|---|---|
| `--product CODE` | the product, when the run files hold several | the only one |
| `--measure M` | an aggregate output column, repeatable | the product's case impact measures |
| `--interactions` | also value each changed input alone | off |
| `--group-by COLUMN` | policy effects by a column of both policy files | none |
| `--minimum-group N` | pool groups of fewer than N policies | 1 |
| `--opening-published DIR`, `--closing-published DIR` | folders of the runs reported at the time | not checked |
| `--output DIR` | where the files go | `movement` under the closing run's output folder |

## The walk

1. **Opening value.** The opening run's headline figure.
2. **Expected movement.** What the opening run itself projects for the same policies at the
   closing date, less the opening value.
3. **Policies.** The closing policy file is valued at the closing date on the whole opening
   basis and set beside the opening run's expected value, policy by policy:

   | Line | Policies | Effect |
   |---|---|---|
   | Policies that left | only in the opening file | their expected value, removed |
   | New business | only in the closing file, issued since the opening date | their value |
   | Policies added in force | only in the closing file, issued earlier | their value |
   | Continuing: in force against expected exits | in both | the opening run expected part of each to lapse or die; it is whole |
   | Continuing: changed contract data | in both, with a difference in the file | the rest of the difference for these policies |
   | Continuing: restarted at the closing date | in both, unchanged | the rest of the difference for these policies |

4. **Assumptions, then economics.** Each table that differs is switched to the closing basis,
   one at a time. The effect is the figure after the switch less the figure before it. Tables
   are compared by content, so a renamed file is not a change.
5. **Residual.** The closing value less the opening value and every effect. It is rounding,
   and the report compares it with a bound on that rounding.

The last switch holds every closing input, so the walk ends at the closing run's own figure in
every bit. AVK stops if it does not.

**Restarted at the closing date.** An annual curve, expense inflation and the IFRS renewal
expense schedule count years from the valuation date. Six months on, the opening run is halfway through year 1 of its curve, and the
closing run starts at year 1 again. A policy with unchanged data then differs from its expected
value per life even if nobody changed an assumption. The line holds that difference. It is zero
for a level curve and a level renewal schedule without inflation. For a policy whose data changed, the same effect is part of
the changed data line.

This holds for present values, reserves and capital, which are the default measures. Some other
columns restart in more ways. A monthly flow such as the increase in reserves or the profit of
the month sets off an opening balance, and the first month of a valuation has none. An amount
per policy that does not fall with the lives, such as the ceded sum assured, shows the same
figure with opposite signs in the first and the third line.

## An example

This uses the two policy files that the demo writes for an IFRS 17 roll-forward, half a year
apart, with lapse rates 10% lower and interest rates 0.2 points higher at the closing date.

```sh
avk demo generate book --product TERM --count 1000 --seed 209
```

```python
import json
from pathlib import Path

import polars as pl

from avk.api import explain_movement

book = Path("book").resolve()
opening = json.loads((book / "valuation.json").read_text())
tables = opening["Inputs"]["Replace"]
tables["policies_term"] = {"Path": str(book / "opening_policies.csv")}
(book / "opening.json").write_text(json.dumps(opening))

lapses = pl.read_csv(book / "basis/lapse_rates_term.csv")
lapses.with_columns(pl.col("value") * 0.9).write_csv(book / "lapses_june.csv")
curves = pl.read_csv(book / "basis/interest_rates.csv")
curves.with_columns(pl.col("value") + 0.002).write_csv(book / "curves_june.csv")
tables["policies_term"] = {"Path": str(book / "closing_policies.csv")}
tables["lapse_rates_term"]["Path"] = str(book / "lapses_june.csv")
tables["interest_rates"]["Path"] = str(book / "curves_june.csv")
(book / "closing.json").write_text(json.dumps(opening | {"Valuation_Date": "2026-06-30"}))

result = explain_movement(
    book / "opening.json", book / "closing.json", measures=["MCEV_BEL_BE"], interactions=True
)
print(result.walk)
```

`MCEV_BEL_BE` counts income as positive:

| Step | Effect | Value after | Alone | Interaction |
|---|---:|---:|---:|---:|
| Opening value | | 4,224,728.56 | | |
| Expected movement over 6 months | -401,201.58 | 3,823,526.98 | | |
| Policies that left (0) | 0.00 | 3,823,526.98 | | |
| New business (210) | 1,270,608.60 | 5,094,135.58 | | |
| Policies added in force (0) | 0.00 | 5,094,135.58 | | |
| Continuing: in force against expected exits (790) | 101,318.81 | 5,195,454.39 | | |
| Continuing: changed contract data (0) | 0.00 | 5,195,454.39 | | |
| Continuing: restarted at the closing date (790) | 4,132.01 | 5,199,586.40 | | |
| `lapse_rates_term` to the closing basis | 91,774.73 | 5,291,361.13 | 91,774.73 | 0.00 |
| `interest_rates` to the closing basis | -20,019.22 | 5,271,341.92 | -19,327.39 | -691.82 |
| Residual | 0.00 | 5,271,341.92 | | |
| Closing value | | 5,271,341.92 | | |

## Order and interactions

The effect of a change depends on what changed before it. Here higher rates cost 19,327.39 on
the opening lapses and 20,019.22 on the closing ones. `--interactions` shows both: `Alone` is
the change made by itself on the closing policies, and `Interaction` is the effect in the walk
less that. With the two tables in the other order the 691.82 would sit in the lapse line. The
total and both ends stay the same.

The default order is every changed parameter table by name, then every changed curve. From
Python, `steps` sets another order, names the steps and groups tables:

```python
from avk.api import MovementStep

steps = [
    MovementStep("Market update", "economic", ("interest_rates",)),
    MovementStep("2026 experience study", "parameter", ("lapse_rates_term", "expenses_term")),
]
```

A changed table in none of the steps becomes a last step, `Unallocated inputs`.

## Reported figures

A figure reported last year may have come from another version of AVK or other inputs.
`--opening-published` and `--closing-published` take the folders of those runs. The walk then
starts and ends at the reported figures, and the part that the run files do not reproduce has
lines of its own, `Opening not reproduced` and `Closing not reproduced`.

## The files

AVK checks all report destinations before writing or removing any report file. If a
destination resolves to an input of either run, choose another output folder.

- `movement.csv`: the walk of every measure, with the inputs each step switched.
- `movement_policies.parquet`: per policy its status, whether its data changed, the lives the
  opening run still expected on the basis of the measures and, per measure `M`, `M__expected`, `M__actual`, `M__effect` and
  `M__in_force`, the part of the effect that comes from staying in force.
- `movement_groups.csv`, with `--group-by`: the policy effects by group. Groups below the
  minimum are pooled in one row with their number and total. If that row would itself be too
  small, the smallest group shown joins it.
- `movement.json`: dates, the digest of every input on both sides, the order, the residuals and
  the contract columns that changed with the number of policies.

## Limits

- The walk explains a difference in a stated order. It does not prove a cause.
- The policy lines compare values with expected values at the closing date. They are not the
  premiums, claims and expenses of the period, so they are not an experience account.
- A policy that left is one line. AVK is not told whether it lapsed, matured or was a claim.
- A book ratio, such as the reserve per life, does not add up over policies. Its policy changes
  are one line. A zero book denominator leaves the ratio and effects that depend on it
  unavailable. If the walk reaches such a point, the residual is unavailable and the report
  gives the reason. Other residuals are still checked against their rounding bounds.
- Months are whole calendar months. A policy counts as new business when its issue month is after
  the opening month.
- The run files' cases play no part, only their base valuations.
- One economic path. The run files must agree on the projection term, the fiscal year, dynamic
  lapses and the scenario source, because no step can switch those.
- Policy files with more than one currency are refused.
- A policy with an undefined value, such as 0/0, counts as zero, as in the run's own totals. A note
  gives the measure and the number of these policies.
- `movement_policies.parquet` and small groups hold policy data. Handle them like the policy
  file.
