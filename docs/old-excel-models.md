# Bring an old Excel model into AVK

AVK reads your workbook as it is. It values the same policies and shows where the two models
differ. Set aside 15 minutes for a small model. You need neither Excel nor an AI to run it, and
AVK never changes your workbook.

## Your first comparison

1. **Make a small copy.** Keep two policies that you can check by hand. Recalculate, save as
   `.xlsx` and close it. The results must be monthly, with separate months for each policy.
2. **Let AVK suggest a map.** The map is a file that says where things stand in your workbook.

   ```sh
   avk compare-excel model.xlsx --suggest-map map.json
   ```

3. **Check the list.** AVK prints what it is sure of, what it could not place, and what it is
   unsure of. Look up each unsure line in your workbook. If one is wrong,
   [correct it in the map](#correct-the-map).
4. **Confirm and compare.** AVK compares nothing while a guess is unsure.

   ```sh
   avk compare-excel model.xlsx --map map.json --confirm all --output comparison.html
   ```

   To confirm only some lines, give their numbers, such as `--confirm 9 13`.
5. **Open `comparison.html`.** The first table has one row for each figure: how many months
   match, and what accounts for the rest. Keep the page private. It contains your policy
   numbers and amounts.

AVK guesses from titles, shapes and the size of the numbers. It asks about a unit when the title
and the size disagree, and about your first month when it is not month 1. It takes what your
workbook lacks, such as discount rates, from its own invented example. The page lists those tables.
AVK changes their values and says which compared figures move. It also names the tables with values
that it does not change, which are zeros and the starts of expense bands.

## Try it on an example first

From a checkout with the development tools installed, run

```sh
python scripts/old_excel_models.py books
avk compare-excel books/term-across.xlsx --suggest-map map.json
avk compare-excel books/term-across.xlsx --map map.json --confirm all --output comparison.html
```

The script writes six invented workbooks with live formulas. Each one differs from AVK in one
rule on purpose, and AVK names it.

| Workbook | Layout | Rule that differs |
|---|---|---|
| `term-across` | Months across the page, rates per mille, outgo below zero | Round each month's expected death benefit to cents |
| `endowment-by-policy` | One sheet for each policy, titles on two lines | Charge renewal expenses on the lives left at month end |
| `annuity-thousands` | All policies on one sheet, amounts in thousands | Pay in advance instead of in arrears |
| `term`, `endowment`, `annuity` | [AVK's own layout](#use-avks-layout-instead), no map needed | The same three rules |

## Correct the map

Open the map in a text editor. Every entry says where one thing stands:

```json
"premiums": {"source": "Premium income", "unit": "thousand", "confirmed": true}
```

| Word | Meaning |
|---|---|
| `source` | The title of the column or row, as your workbook writes it. Two lines of titles are joined with a space |
| `cell` | One cell, such as `Basis!C5`. Use it for a single value |
| `constant` | A value that the workbook does not state |
| `unit` | `fraction`, `percent`, `per_mille`, `thousand`, `lakh`, `million` or `crore`. Amounts of policies use `scale` |
| `negative` | `true` when your workbook shows outgo below zero |
| `keys` | The rows of AVK's table that the value fills, such as `{"field": "male"}` |
| `confirmed` | `true` when you checked it. AVK stops while an entry says `false` |

A block of values also has a `place`:

- `sheet` names the sheet. For one sheet per policy, use `sheets` with each policy number:
  `{"Pol 2001": "2001", "Pol 2002": "2002"}`.
- `first_cell` is the cell of the first month, age, year or policy number. `last_cell` is the
  opposite corner of the block.
- `direction` is `down` or `across`.
- `headings` holds the rows of the titles, such as `4:5`. For a block that runs across, it holds
  their columns, such as `A:B`.

To add a figure, copy an entry under `figures` and use AVK's name for it, such as `deaths`,
`lapses`, `death_benefits` or `renewal_expenses`. To leave one out, delete its entry. Run
`avk import fields --product TERM` for the names of the policy fields. Month 0 is the valuation
date. AVK adds `month_shift`, which stands beside `figures`, to your month number. Use `1` if your
first month is 0.

Every row of results needs its policy number. Two places may not give different values for the same
rate. AVK stops and names the cells.

If AVK picks the wrong product, suggest again with `--product`, such as
`--product DEFERRED_ANNUITY`, and another name for the map.

## Ask your AI to help

This is optional. [Connect your AI](connect.md) and ask: "Use AVK to map the workbook at
`~/models/term.xlsx`." The AI sees sheet names, titles, the kind of each cell, codes such as
`Monthly`, and policy numbers in the map or beside results. AVK shows it no amounts, and hides long
numbers inside texts. If AVK finds no policy data, it shows only the first row of each block. Your
AI may have tools of its own that read files, so give it only invented or anonymous policies.

AVK checks the AI's map like any other and saves it. You confirm each entry that AVK is not sure
of itself, with the command that the AI shows you.

## Read a difference

The difference is Excel less AVK. AVK compares the unrounded numbers to one part in a
billion. It shows trial values for each applicable change and their combinations.
AVK changes payment timing first, then the lives charged, then rounds.

- Round a monthly premium, benefit, commission, renewal expense, income or payment to cents.
- Apply the expense per opening life to the closing lives.
- For a deferred annuity, rerun the policy with the other payment timing.

**Numerical match** means the figures agree within that limit. Check every marked
trial. Rounding can hide a second change even when the original figures agree.
**Unexplained** means neither AVK nor any trial matches. Check the
first such month. Compare the opening lives, rates and dates before changing a benefit.
A match shows what reproduces the number. It cannot establish the author's intent.

## Use AVK's layout instead

Without `--map`, AVK expects its own sheets. This suits a workbook that you build for the
comparison. Use the closest example as a template. Keep the sheet names and headings. Link cells to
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

## What this covers

This checks one product, one valuation and the best-estimate or shared monthly figures that the
map lists. It does not compare yearly results, totals of many policies, other bases or the
formulas themselves. Rates that vary by age and duration together cannot be mapped.

Use `TERM`, `NONPAR_SAVINGS`, `DEFERRED_ANNUITY` or an enabled product with the same inputs. If
you need new rules, [make a product](extending.md) or [connect an AI](connect.md) and ask it to
use `build_product` with your rules and invented checks. Review and enable the package before
comparing again. Do not send real policies.

Use a small, self-contained workbook. Remove macros, external links, data connections,
embedded files and images. Unhide very hidden sheets. Keep at most 50 policies,
50,000 cells, 256 characters per value, 128 workbook parts, 4 MiB on disk and
12 MiB unpacked. Use plain cell references. Bracketed table references are rejected
along with references to other workbooks.
