# Good first issues

Five small tasks that need no knowledge of the whole engine. Each names where to look and how
you know it is done. Say in an [issue](https://github.com/actuary-dev/actuary-valuation-kit/issues)
that you are taking one, then follow [CONTRIBUTING](../CONTRIBUTING.md).

## 1. Prove "another input table for one case" for the immediate annuity

*For an actuary who reads a little Python.*

A case can replace an input table for that case alone (`overrides`). No independent calculation
proves it yet: it is marked **open** for each product in [reference cases](reference-cases.md).

- **Where:** `tests/immediate_annuity/`, the test file that holds the reference cases, and
  `tests/reference_cases/coverage.json`.
- **What:** value a few policies with one case that replaces the mortality table, and compare
  with the plain-Python calculator reading the replacement table.
- **Done when:** the comparison passes at the existing tolerances and the page, written by
  `python tests/reference_cases/render.py`, no longer says open for this product.

## 2. Write the credit life product page

*For an actuary. No code.*

`CREDIT_LIFE` can be run, but has no page in `docs/products/`.

- **Where:** `src/avk/products/credit_life/` for the formulas, and
  [immediate annuity](products/immediate-annuity.md) as the pattern.
- **What:** what the product pays, the timing of each cash flow, its parameters, and how to run
  its invented demo.
- **Done when:** `docs/products/credit-life.md` exists, its commands run as written, and
  [the documentation index](index.md) links to it.

## 3. Say which Term settings change nothing

*For a Python developer.*

Term asks for `Setback in years` and `Use Male Mortality for Female` and does not use them. A user
who changes one sees the same results and no message. This is one of the open faults in the
[validation report](validation-report.md).

- **Where:** the input check of Term in `src/avk/products/term/`, and
  `test_a_setting_moves_a_figure_or_is_reported` in `tests/validation/test_known_faults.py`.
- **What:** when either setting is not zero, `avk check` says that Term does not use it.
- **Done when:** the test passes for both settings without its "known fault" mark, and no saved
  result changes.

## 4. Add a published example to the validation

*For an actuarial student. A little Python.*

AVK is compared with two published sources so far: an example of the IFRS 17 standard and a life
table of the Society of Actuaries.

- **Where:** `tests/validation/test_published_examples.py`, and the table in the
  [validation report](validation-report.md).
- **What:** another value from a public source that a Term run can reproduce, such as the premium of
  a term assurance from the same life table.
- **Done when:** the test names the document and the page, passes, and has its row in the report.

## 5. Try the first five minutes on a Mac

*For anyone with a Mac. No code needed to start.*

There are guides for [Windows](WINDOWS.md) and [Linux](LINUX.md), none for macOS, and the checks
do not run on it.

- **What:** follow [getting started](getting-started.md) in an empty folder. Note the times, the
  macOS version, the chip, and every step that is unclear or fails.
- **Done when:** your notes are in an issue. A short `docs/MACOS.md` is a welcome second step.
