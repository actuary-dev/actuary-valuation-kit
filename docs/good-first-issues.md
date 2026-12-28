# Good first issues

Ten small tasks. Six need no code, and none needs knowledge of the whole engine. Say in an
[issue](https://github.com/actuary-dev/actuary-valuation-kit/issues) that you are taking one, then
follow [CONTRIBUTING](../CONTRIBUTING.md). Use invented data only.

## Without code

### 1. Try the first five minutes on a Mac

*For anyone with a Mac that has an Apple chip (M1 or later).*

Nobody has tried AVK on macOS yet, and the checks do not run on it. Its engine makes machine code for
the processor it finds, and has not met an Apple chip yet.

- **Where:** [getting started](getting-started.md), in an empty folder.
- **What:** note the times, the macOS version, the chip, and every step that is unclear or fails.
- **Done when:** your notes are in an issue. A short `docs/MACOS.md` is a welcome second step.

### 2. Write the credit life page

*For an actuary.*

`CREDIT_LIFE` can be run, but has no page in `docs/products/`.

- **Where:** a new `docs/products/credit-life.md`, with
  [immediate annuity](products/immediate-annuity.md) as the pattern. The formulas are in
  `src/avk/products/credit_life/`.
- **What:** what the product pays, when each cash flow falls, its parameters, and how to run its
  invented demo.
- **Done when:** the page exists, its commands run as written, and
  [the documentation index](index.md) links to it.

### 3. Write the page for the three riders

*For an actuary.*

The accidental death, critical illness and disability riders can be run and have no page either.

- **Where:** a new `docs/products/riders.md`. The formulas are in `src/avk/products/rider/`.
- **What:** one page for all three: what each pays, what happens to the premium after a claim, and
  what differs between them.
- **Done when:** the page exists, its commands run as written, and the index links to it.

### 4. Answer a question about leaving in the month of maturity

*For an actuary who knows savings products.*

In a mass lapse stress, should a policy that matures in the first month still be able to leave? AVK
lets the share leave before the maturity benefit is paid. The product pages do not say so.

- **Where:** "mass lapse in the month of maturity" in [reference cases](reference-cases.md), and the
  pages for [savings](products/savings.md) and [universal life](products/universal-life.md).
- **What:** what is usual, with a public source if there is one.
- **Done when:** the answer is in an issue, and both pages have one sentence on what AVK does.

### 5. Try the audit workbook outside Excel for Windows

*For anyone with Excel for Mac, Excel on the web or LibreOffice.*

The workbook has been recalculated in Excel for Windows only.

- **Where:** **Audit workbook** in the Studio, and the page [Excel workbook](excel-replica.md).
- **What:** open a workbook of five policies, choose another policy on **Control**, and read the
  verdict on **Checks**.
- **Done when:** an issue names the program, its version and the verdict, and the page says which
  programs were tried.

### 6. Write a glossary of the results

*For an actuarial student.*

The results use short names: BEL, CSM, RA, PVFP and others. No page explains them in plain words.

- **Where:** a new `docs/glossary.md`. The names and descriptions are in the
  [output dictionary](reference/output-dictionary.md).
- **What:** the 20 names you met first, one sentence each, with the sign AVK gives them. The signs are
  in [output conventions](output-conventions.md).
- **Done when:** the page exists and the index links to it.

## With a little Python

### 7. Add a published example to the validation

*For an actuarial student.*

AVK is compared with two published sources so far: an example of the IFRS 17 standard and a life
table of the Society of Actuaries.

- **Where:** `tests/validation/test_published_examples.py`, and the table in the
  [validation report](validation-report.md).
- **What:** another value from a public source that a Term run can reproduce, such as the premium of
  a term assurance from the same life table.
- **Done when:** the test names the document and the page, passes, and has its row in the report.

### 8. Prove "another input table for one case" for the immediate annuity

*For an actuary who reads Python.*

A case can replace an input table for that case alone (`overrides`). No independent calculation
proves it yet: it is marked **open** in [reference cases](reference-cases.md).

- **Where:** `tests/immediate_annuity/test_reference_cases.py` and
  `tests/reference_cases/coverage.json`.
- **What:** value a few policies with one case that replaces the mortality table, and compare with
  the plain-Python calculator reading the replacement table.
- **Done when:** the comparison passes at the existing tolerances, and the page, written by
  `python tests/reference_cases/render.py`, no longer says open for this product.

### 9. Prove an expense shock that lasts some months

*For an actuary who reads Python.*

The same file proves a mortality and an interest shock in months 13 to 24, but not an expense or
inflation shock. The calculator gives one present value and would have to list each month's expense.

- **Where:** `test_a_shock_limited_to_some_months` in
  `tests/immediate_annuity/test_reference_cases.py`, the calculator beside it, and
  `tests/reference_cases/coverage.json`.
- **Done when:** the case passes at the existing tolerances and is no longer marked **open**.

### 10. Say which credit life setting changes nothing

*For a Python developer.*

Credit life asks for `prudent_margin_mortality` and does not use it, because its death rate is
prescribed. A user who changes it sees the same results and no message. Term already warns about its
own settings of this kind.

- **Where:** `unread_settings` of the factory in `src/avk/products/credit_life/`. The list `UNREAD` in
  `src/avk/products/term/validation.py` shows how Term does it.
- **What:** when the margin is not zero, `avk check` says that credit life does not use it.
- **Done when:** a test like `test_a_setting_moves_a_figure_or_is_reported` in
  `tests/validation/test_known_faults.py` passes for credit life, and no saved result changes.
