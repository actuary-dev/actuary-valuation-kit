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
has several sheets or introductory rows. If mapped formulas need recalculation, open the
workbook in Excel, save it, and import again.

When codes identify records outside the valuation scope, state an exclusion and its reason,
for example a lapsed policy or another product. Give each distribution channel the number
your lapse and commission tables use for it. AVK checks this when you attach the book to a
basis. The preview shows sample conversions with masked identifiers and counts by frequency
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

## Import a unit-linked or participating book

These books can have more than one table. Each table has its own extract and its own mapping,
and all tables are written together or not at all.

| Product | Table | Holds | Needed |
| --- | --- | --- | --- |
| UNIT_LINKED | `policies_ul` | One row for each policy | Yes |
| UNIT_LINKED | `policy_funds_ul` | One row for each fund that a policy holds | Yes |
| PARTICIPATING | `policies_par` | One row for each policy, with its bonus and asset share | Yes |
| PARTICIPATING | `par_policy_capital` | Capital of each policy, from an earlier capital run | No |

### Unit-linked walkthrough

Map each table with `--table`. The word `all` gives one answer to every field that can take it
and has none yet: here, amounts in single currency units, one date format, terms in years and
no optional column. Read `avk import questions` before you use it on your own extract.

```sh
avk demo generate linked --product UNIT_LINKED --count 8 --seed 209
avk import fields --product UNIT_LINKED --table policy_funds_ul
avk import propose linked/policies.csv --product UNIT_LINKED --table policies_ul --name ul-policies --out ul-policies.json
avk import set ul-policies.json all --scale 1
avk import set ul-policies.json all --dates "%Y-%m-%d"
avk import set ul-policies.json all --unit years
avk import set ul-policies.json all --unit annual
avk import set ul-policies.json all --absent
avk import set ul-policies.json "Age at Policy Start" --unit completed
avk import set ul-policies.json "Policy Status"
avk import set ul-policies.json Currency
avk import confirm linked/policies.csv --mapping ul-policies.json --by "A. Actuary" --save mappings
avk import propose linked/policy_funds.csv --product UNIT_LINKED --table policy_funds_ul --name ul-funds --out ul-funds.json
avk import set ul-funds.json all --scale 1
avk import set ul-funds.json all --dates "%Y-%m-%d"
avk import set ul-funds.json all --unit fraction
avk import set ul-funds.json all --absent
avk import confirm linked/policy_funds.csv --mapping ul-funds.json --by "A. Actuary" --save mappings
```

List the tables in a book file, here `linked-book.json`. Its paths start from its own folder.
The control totals are optional and come from your source system.

```json
{
  "schema": "avk.import-book/1",
  "product": "UNIT_LINKED",
  "tables": {
    "policies_ul": {
      "source": "linked/policies.csv",
      "mapping": "mappings/ul-policies/v1.json",
      "controls": {"rows": 8}
    },
    "policy_funds_ul": {
      "source": "linked/policy_funds.csv",
      "mapping": "mappings/ul-funds/v1.json"
    }
  }
}
```

```sh
avk import preview linked-book.json --date 2025-12-31
avk import write linked-book.json --date 2025-12-31 --out linked-import
avk import verify linked-import --source linked-book.json
avk import use linked-import --run-file linked/valuation.json --out linked-run.json --allow-demo-basis
avk run linked-run.json
```

### Participating walkthrough

```sh
avk demo generate par --product PARTICIPATING --count 8 --seed 209
avk import propose par/policies.csv --product PARTICIPATING --table policies_par --name par-policies --out par-policies.json
avk import set par-policies.json all --scale 1
avk import set par-policies.json all --dates "%Y-%m-%d"
avk import set par-policies.json all --unit years
avk import set par-policies.json all --unit annual
avk import set par-policies.json "Age at Policy Start" --unit completed
avk import set par-policies.json "Policy Status"
avk import set par-policies.json Currency
avk import confirm par/policies.csv --mapping par-policies.json --by "A. Actuary" --save mappings
```

The book file, `par-book.json`, lists one table. Add `par_policy_capital` when the parameter
`stress_capital_source` is 1. See [stress capital](../products/participating.md#stress-capital).

```json
{
  "schema": "avk.import-book/1",
  "product": "PARTICIPATING",
  "tables": {
    "policies_par": {
      "source": "par/policies.csv",
      "mapping": "mappings/par-policies/v1.json"
    }
  }
}
```

```sh
avk import preview par-book.json --date 2025-12-31
avk import write par-book.json --date 2025-12-31 --out par-import
avk import verify par-import --source par-book.json
avk import use par-import --run-file par/valuation.json --out par-run.json --allow-demo-basis
avk run par-run.json
```

### What is checked across the tables

- A row that names an unknown policy stops the import.
- The rows of an excluded policy are excluded with it, and the preview counts them.
- A policy with a rejected fund row is rejected with all its rows, because part of its data is
  missing. As with other rejected rows, writing then needs `--accept-rejected` and a reason.
- The product's own checks follow: each policy has the rows it needs, no fund is listed twice,
  premium allocations add up to 1, and dates and product codes agree with the policy.
- `avk import use` runs the full input check of the run file. It refuses the book when the basis
  does not hold one of its funds, plans, strategies or channels.

The preview gives rows, money and units for each table, before and after conversion.

### What you must decide yourself

AVK checks figures, not company policy. Settle these points with your fund and bonus policies:

- **Unit-linked:** the unit prices and charges in `ul_funds`, how your system allocates premiums
  to closed funds, the price behind a highest-price guarantee, and which units come from top-ups.
- **Participating:** which declared bonus is already in the vested bonus, how the asset share is
  built up and whether it was scaled, and when a policy counts as revived or paid-up.

The importer asks for a yearly premium for these two products and does not convert instalments.
[Valuation Studio](../studio.md) imports books with one table only.

## Reuse the mapping next month

Keep the version saved by `confirm`. Preview the next extract with that mapping,
the new valuation date and fresh controls. Review changes in counts, codes, columns
and the treatment of rejected rows. When the decisions change, revise a draft,
confirm it and retain the new version with the import it produced.

The workflow covers one supported policy product at a time. A mixed extract can be
used when codes and stated exclusion rules identify all other products.
The importer does not query SQL or derive age at entry from a date of birth.

Mapping confirmation records who reviewed the conversion rules. Approval of the input
book, valuation basis and results follows your own governance process.
