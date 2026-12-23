# Tracing a headline figure to its policies

A case moves the best-estimate liability. Which policies moved it? `avk contributions`
projects the run file again and writes what every policy adds to each headline figure at one
projection step, then proves that the policies make the figure up.

```sh
avk demo generate book --product TERM --count 1000 --seed 209
avk run book/cases.json
avk contributions book/cases.json --case "mortality increase" \
    --published book/output/cases --top 5
```

For every measure the command prints the headline, whether the policies reproduce it bit for
bit, whether it equals the figure the finished run published, and the policies with the
largest change with one line for all others. It exits with 1 when a figure is not reproduced.
The same analysis is `avk.api.policy_contributions` and `avk.api.largest_contributions`.
Published aggregate CSVs must have distinct column names. Choose an output folder where
the report files will leave all inputs intact.

| Option | Meaning | Default |
|---|---|---|
| `--case NAME` | project this case beside the base and show the change | base only |
| `--measure M` | an aggregate output column, repeatable | the product's case impact measures |
| `--step N` | projection step | the headline step: 1, or 0 for participating |
| `--published DIR` | folder of a finished run of the same file; its figures must be equal | not checked |
| `--output DIR` | where the files go | `contributions` under the run's output folder |

## The files

`<CODE>_<case or Base>_contributions.parquet` has one row per policy in book order:
`Policy_Number` (text), `Projection_Step` and the measures. With a case each measure `M` has
the columns `M__base`, `M__case` and `M__change`. The base and case columns keep undefined
values. Each side counts an undefined value as zero before subtracting, so the policy changes
add up to the change in the book total, subject to rounding.

A **book ratio**, such as the reserve per life, does not add up over policies. It is written as
its two additive parts, `M__numerator` and `M__denominator`. A policy's part of the ratio is its
numerator divided by the book's denominator. Those parts add up to the ratio, and the list of
largest policies uses them. If the book denominator is zero on either side, the ranking is
unavailable and the report gives the reason.

`contributions_reconciliation.csv` has one row per product, scenario and measure:

| Column | Meaning |
|---|---|
| `Headline` | the figure from the projection, as a run publishes it |
| `From_Policies` | the written policy rows read back and added in the projection's order: in book order within blocks of 1,024 policies, then block by block |
| `Exact` | `Headline` and `From_Policies` are equal in every bit |
| `Independent_Sum`, `Residual` | the correctly rounded total of the same rows, and the headline less it: rounding only |
| `Undefined_Policies` | policies with undefined values on this side, which count as zero in the totals |
| `Published`, `Matches_Published` | the finished run's figure, when a folder was given |
| `Reason` | explains when a ratio is unavailable because the book denominator is zero |

Batch size, thread count and input format do not change a value. Policies are streamed, so
memory depends on the batch size and not on the number of policies.

## Limits

- One economic path. With many paths a policy has a different value on each, so such a run
  file is refused.
- Both sides must have the same policies in the same order. To explain a case that replaces
  policy data, compare two runs with `avk movement`.
- A contribution says how much of a figure, or of its change, sits in a policy. It does not
  say why it moved.
- The files hold policy numbers and amounts. Handle them like the policy file.
