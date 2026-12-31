# Bring an old Excel model into AVK

Start with two policies you can check by hand. Keep your original workbook. In a copy,
put the inputs and results on the sheets below. AVK runs the same policies and writes one
page you can open in a browser. You need neither Excel nor an AI to run the comparison.

## Try the three examples

From a checkout with the development tools installed, run

```sh
python scripts/old_excel_models.py books
avk compare-excel books/term.xlsx --output term.html
avk compare-excel books/endowment.xlsx --output endowment.html
avk compare-excel books/annuity.xlsx --output annuity.html
```

The script writes invented policies and assumptions. Each workbook calculates its results
with live Excel formulas. Change a premium or opening account, recalculate and save to try
another amount. The examples use fixed ages, dates, table rows and payment schedules.

| Workbook | What to look for | Rule used in the example |
|---|---|---|
| Level term | Two months of cover | Round each month's expected death benefit to cents |
| Level premium endowment | The last year of premiums, deaths, lapses, expenses and maturity | Charge renewal expenses on the lives left at month end |
| Deferred annuity | Vesting and the first two income payments | Pay in advance instead of in arrears |

## Set up a copy

Use the closest example as a template. Keep the sheet names and headings. Link cells to
your own calculations **inside the same workbook**. Recalculate and save a trusted copy
as `.xlsx`. AVK reads the saved values. It never runs Excel, macros or workbook formulas.
A saved value can be stale. If AVK flags a calculation, check the named cell and save again.

1. On **Assumptions**, put the product code in B1, the valuation date in B2
   (`YYYY-MM-DD`) and the projection years in B3 (1 to 100). Keep the labels
   `Product`, `Valuation date` and `Projection years` in column A.
   Put `Table` and `Sheet` in A4 and B4. Put `Fiscal start month` in A5 and
   a number from 1 to 12 in B5. Older copies can use any spare row below row 4.
   If omitted, AVK uses January. Check this
   month, the valuation date and the scenario in the report before comparing rates.
   Pair each AVK table name with its sheet on the following rows.
   For example, put `mortality` beside `Rates` to use the
   age, field and value columns on **Rates**. Use annual rates as fractions.
   Supply all the tables the product needs. AVK checks them before projecting.
2. On **Policies**, use one row per policy. Put the field names in row 1.
   Run `avk import fields --product TERM` for the list for term. Keep policy numbers
   as text, including any leading zeros. Use the same currency throughout.
3. On **Results**, start row 1 with `Policy Number` and `Month`. Follow them with
   AVK formula names such as `premiums`, `deaths` and `death_benefits`.
   Give each policy and month one row. Month 0 is the valuation date.
   Use numeric cells for months and results. Use percentages only for rates, such
   as `q` and `w`. Leave a figure blank to omit it. AVK counts each populated row
   once. A compared row has at least one recognised figure. A blank row has only
   the policy and month. Other rows without recognised figures are unmapped.
4. Run `avk compare-excel copy.xlsx --output check.html`. Open the page and look at
   **Cells AVK could not map** first. Check extra columns and sheets there. Correct a
   heading or move a figure into Results and run again. Keep the page private. It
   contains your policy numbers and amounts.

## Read a difference

The difference is Excel less AVK. AVK compares the unrounded numbers to one part in a
trillion. It shows trial values for each applicable change and their combinations.
AVK changes payment timing first, then the lives charged, then rounds.

- Round a monthly premium, benefit, commission, renewal expense, income or payment to cents.
- Apply the expense per opening life to the closing lives.
- For a deferred annuity, rerun the policy with the other payment timing.

**Numerical match** means the figures agree within that limit. Check every marked
trial. Rounding can hide a second change even when the original figures agree.
**Unexplained** means neither AVK nor any trial matches. Check the
first such month. Compare the opening lives, rates and dates before changing a benefit.
A match shows what reproduces the number. It cannot establish the author's intent.

## What this covers

This checks one product, one policy table, one valuation and the listed best-estimate
or shared monthly figures. It does not compare other bases, totals, unlisted months or
every formula. It does not infer a product from an unfamiliar layout.

Use `TERM`, `NONPAR_SAVINGS`, `DEFERRED_ANNUITY` or an enabled product with the same
input layout. To choose a product yourself, add `--product MY_TERM`. If you need new
rules, [make a product](extending.md) or [connect an AI](connect.md) and ask it to
use `build_product` with your rules and invented checks. Review and enable the package
before comparing again. Do not send real policies.

Use a small, self-contained workbook. Remove macros, external links, data connections,
embedded files and images. Unhide very hidden sheets. Keep at most 50 policies,
50,000 cells, 256 characters per value, 128 workbook parts, 4 MiB on disk and
12 MiB unpacked. Use plain cell references. Bracketed table references are rejected
along with references to other workbooks.
