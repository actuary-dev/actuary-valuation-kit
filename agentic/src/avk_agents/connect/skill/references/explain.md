# Compare and explain

Pick by question. Each command recalculates or reads results and says when two things are not
comparable. Pass that on instead of comparing anyway.

| Question | Command |
|---|---|
| What does a shock change? | `cases_impact.csv` of the run |
| Which policies make up a figure, or its change under a case? | `avk contributions` |
| Why did the figure move between two dates or two bases? | `avk movement` |
| How is this figure calculated? | `avk trace` |

```sh
avk contributions work/demo/cases.json --case "mortality increase" --top 5 --output work/why
avk movement opening/valuation.json closing/valuation.json --output work/movement
avk job submit work/demo/cases.json --store work/jobs
avk compare <job id> --store work/jobs
avk trace <job id> --store work/jobs --product TERM --measure CASHFLOWS_BE_RESERVES_BE --step 1
```

`contributions` and `movement` start from run files; `compare` and `trace` start from a job, whose id
`avk job submit` prints.

## Write the answer

1. The figure, before and after, with the difference in the book's currency.
2. The causes, largest first, from the command's output. Say what is left unexplained.
3. The run, column, basis, case and step.
4. What would check it: the largest policies, or the formula from `avk trace`.

Percentages of a negative base change sign: `cases_impact.csv` divides by the signed base,
`avk compare` by its size. Prefer the difference in money.
