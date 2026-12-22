# Import a policy extract

Use this workflow to turn a CSV, Excel or Parquet extract into a validated AVK
policy book. Start with an invented TERM book. Run these commands in a folder
where you can create the files shown.

```sh
avk demo generate book --product TERM --count 8 --seed 209
avk import propose book/policies.csv --product TERM --name term-demo --out draft.json
avk import set draft.json "Policy Start Date" --dates "%Y-%m-%d"
avk import set draft.json "Policy Term (Years)" --unit years
avk import set draft.json "Premium Payment Term" --unit years
avk import set draft.json "Age at Policy Start" --unit completed
avk import set draft.json "Sum Assured" --scale 1
avk import set draft.json "Premium Amount" --unit annual --scale 1
avk import set draft.json "Policy Status"
avk import set draft.json Currency --constant INR
avk import confirm book/policies.csv --mapping draft.json --by "A. Actuary" --save mappings
avk import preview book/policies.csv --mapping mappings/term-demo/v1.json --date 2025-12-31 --control rows=8
avk import write book/policies.csv --mapping mappings/term-demo/v1.json --date 2025-12-31 --control rows=8 --out imported
avk import verify imported --source book/policies.csv
avk import basis book/valuation.json --product TERM
avk import use imported --run-file book/valuation.json --out imported-run.json --allow-demo-basis
avk check imported-run.json
avk run imported-run.json
```

The new run file points to the imported book and writes results to
`imported-run.json.output`. The demonstration basis is intended for this exercise.
For a valuation, supply the basis for the book and review its effective date, modal factors,
reinsurance terms, expense units and projection term.

The same workflow is a screen in [Valuation Studio](../studio.md): open **Import policies**, drop
the file and follow the four steps.

## Answer mapping questions

`avk import fields --product TERM` shows which columns the product reads and what
their values mean. A familiar header can suggest a match, but a column headed
`PREM` can hold an annual amount or one instalment. Review the unit and scale,
the date format and century, the separator used in numbers, the definition of age at entry
and the meanings of the frequency, status and other codes. For a uniform value
that the extract omits, give an explicit constant, as the walkthrough does for currency.

Use `avk import questions book/policies.csv --mapping draft.json` to see the remaining
decisions. For Excel, select the worksheet and header row at proposal time when the workbook
has several sheets or introductory rows. When codes identify records outside the valuation
scope, state an exclusion and its reason, for example a lapsed policy or another product.
Give each distribution channel the number your
lapse and commission tables use for it. AVK checks this when you attach the book to a basis.
The preview shows sample conversions with masked identifiers and counts by frequency
and start year.

## Review rejected and excluded rows

Exclusions apply before row checks. AVK rejects rows with missing or repeated identifiers,
unreadable or ambiguous dates or numbers, unmapped codes, invalid terms or other row
errors. Every retained copy of a repeated identifier is rejected. A footer without an
identifier is rejected, even if the footer amount can be read. Blank lines are counted
separately. The preview gives counts and the first source row for each reason.
Correct the extract and preview again, or record why valuation can proceed without the
rejected rows using `--accept-rejected` when writing. Product validation errors and failed
controls stop publication.

The import folder contains the Parquet, the mapping and an aggregate import record.
It also contains a CSV for each of the rejected or excluded sets that has rows. Those CSVs
hold the original data, so handle them with the same care as the extract itself.

## Reconcile the totals

For each amount and the data row count, AVK checks that the source equals the sum of
excluded, rejected and accepted rows. The row control counts data rows after the header,
with blank rows shown separately. Unreadable amount cells are counted separately from
the amounts AVK can sum. You can supply an independent source-system total with
`--control "Sum Assured=5000000"`, or use `written:` before a field name for a
control in the output unit.

Suppose the retained book has two instalments in the same currency and scale.
The source premium total is 300. The valuation book stores annual premiums.

| Frequency | Rows | Source instalment | Modal factor | Annual premium |
| --- | ---: | ---: | ---: | ---: |
| Monthly | 1 | 100 | 0.0875 | 1,142.857142857143 |
| Annual | 1 | 200 | 1 | 200 |
| Total | 2 | 300 | | 1,342.857142857143 |

AVK divides each group's source total by its modal factor and checks the sum against
the figure read back from Parquet. Reconciliations allow a difference of 1e-9 times the
larger magnitude plus 1e-6. A CLI control requires an exact tie. The Python API can
also record an explicit absolute tolerance for an individual control.

## Reuse the mapping next month

Keep the version saved by `confirm`. Preview the next extract with that mapping,
the new valuation date and fresh controls. Review changes in counts, codes, columns
and the treatment of rejected rows. When the decisions change, revise a draft,
confirm it and retain the new version with the import it produced.

The workflow covers one supported policy product at a time. A mixed extract can be
used when codes and stated exclusion rules identify all other products. Unit-linked
and participating books need additional data handled by their product workflows.
The importer does not query SQL or derive age at entry from a date of birth.

Mapping confirmation records who reviewed the conversion rules. Approval of the input
book, valuation basis and results follows your own governance process.
