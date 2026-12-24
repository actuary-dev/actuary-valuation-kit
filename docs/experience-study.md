# Experience study

`avk experience` compares the lapses or deaths of a period with those your current table expects.
It can also propose a new table and a run file that shows what the proposal would do to the
valuation. It never changes the current basis: a proposal is a separate file that nobody has
approved.

```sh
avk experience run.json lapses.csv --table lapse_rates_term --group-by year --output study --propose
```

It covers two annual probability tables of Term assurance: `lapse_rates_term` and `mortality`.

## The experience file

A CSV or Parquet file with one row per cell of the table, or one row per policy and year.

| Column | Meaning |
|---|---|
| `year`, `channel` | For `lapse_rates_term`: policy year from 1 and distribution channel. |
| `age`, `field` | For `mortality`: age and `male`, `female` or `transgender`. |
| `Exposure_Years` | **Initial exposure** in years. A policy that lapses or dies counts for its whole year, because the table holds annual probabilities. |
| `Events` | The number of lapses or deaths, a whole number. |
| `Exposure_Amount`, `Event_Amount` | Optional, given together: exposure years times the amount, and the amount of the events. |
| `Loading` | Optional, for `mortality`: the loading for smoker status and sum assured that the model multiplies the rate by. |

The key columns are those of the table file. A key outside the table is treated as the model treats
it: policy years clamp at both ends, ages clamp above the table and are refused below it, and an
unknown channel is refused. Missing, negative and impossible values are refused with the row.
Other columns are not used and never written out. With one, such as a policy number, a warning
counts the rows that repeat an earlier row in every column, because each row counts.
CSV identifiers are read as text, so `001` and `1` count as different policy numbers.

## The figures

- **Expected events** are exposure times the current rate, row by row. The rate is the table's own,
  before margins, shocks and case overrides. A loaded rate stops at 1.
- **A/E** is actual events divided by expected events. It is blank where none are expected.
- **The 95% interval** treats the events as Poisson and uses the approximation
  `(sqrt(events) -/+ 0.98)^2 / expected`. It is blank below 5 events. A/E by amount has no interval.
- **Credibility** is the weight of your own data: `Z = min(1, sqrt(expected events / 1,082.22))`.
  With 1,082.22 events, the result is within 5% of the truth with 90% probability:
  `(1.645 / 0.05)^2`. Set your own standard with `--full-credibility`.
- **The factor** is `Z x A/E + (1 - Z) x 1`. With `--weight amounts` it uses A/E by amount.
  Credibility still comes from the number of events, so it overstates how much amounts can be
  trusted when a few large policies dominate.

`--group-by` names the key columns that get a factor each. Without it, one factor covers the whole
table. A group without data, or with fewer than `--minimum-events`, keeps a factor of 1.

## An example

An invented period, with a current lapse rate of 10% in policy year 1 and 4% in year 2:

| Year | Exposure | Events | Expected | A/E | 95% interval | Z | Factor | New rate |
|---|---|---|---|---|---|---|---|---|
| 1 | 1,000 | 80 | 100 | 80% | 63.4% to 98.5% | 30.4% | 0.9392 | 9.39% |
| 2 | 200 | 0 | 8 | 0% | blank | 8.6% | 0.9140 | 3.66% |

Year 2 shows why credibility matters: no lapse at all among 8 expected moves the rate by 9%, not to
zero.

## The files

| File in the output folder | Content |
|---|---|
| `experience_by_cell.csv` | Each cell with data, and the factor applied to it. |
| `experience_by_group.csv` | Each group and its factor. |
| `experience.json` | The totals, parameters, digests, warnings, notes and definitions. |
| `lapse_rates_term_proposed.csv` | With `--propose`: the current table with only the value column changed. Rates stop at 1. |
| `proposal.json` | With `--propose`: the status `proposed`, the digests of both tables and of the experience file, the factors, and any rate held at 1. |
| `shadow_run.json` | With `--propose`: your run file with one case, `Proposed basis`, on the proposed table. It names local paths. Its other cases are left out. |

AVK checks the report and proposal destinations against the inputs before writing those files.

A folder holds one study. Files of another study and inputs of the run are never replaced.

## From a proposal to a basis

1. Run `avk run study/shadow_run.json`. The case impacts show the effect of the proposal.
2. Review the study. The proposal is a starting point for judgement.
3. To adopt it, name the proposed file under `Inputs.Replace` in a new run file.
4. Run `avk approvals digest NEW_RUN_FILE` and have that set approved
   ([assumption sets](operator.md#assumption-sets-and-approvals)).

Do not approve the set of `shadow_run.json`: an assumption set holds the tables of the base, and the
proposed table is only in the case.

In Python the steps are `api.experience_study`, `api.propose_table` and `api.shadow_run`.

## Limits

- No trend, no smoothing between cells, and no select period beyond the table's own keys.
- Events are treated as independent. An epidemic or a mass lapse breaks that.
- The table holds independent annual rates. Deaths during the year reduce the exposure to lapse, so
  adjust the lapse exposure when deaths are frequent.
- The model lets policies lapse only at the end of a paid period, and after the premium payment term
  only when `lapses_after_payment_term` is 1. Leave out exposure in which no lapse could happen.
- A mortality proposal leaves `reinsurance_mortality` as it is, so ceded premiums keep the present
  rates while the claims change.
- When other products of the run file read the same table, a proposal moves them too. The notes
  name them.
