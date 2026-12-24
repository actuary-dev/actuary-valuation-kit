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

## 3. Check documentation links automatically

*For a Python developer.*

Nothing checks the links between pages. One is broken now: `agentic/docs/operations.md` points to
`interfaces.md#tuning-experiments-wp15`, and that heading has another address.

- **Where:** a small script in `scripts/` that uses the standard library only, and a test.
- **What:** for every Markdown file in the repository, check that each relative link names a file
  that exists and, after a `#`, a heading in it.
- **Done when:** the script reports the broken link above, you have repaired it, and the test
  fails if a link breaks again.

## 4. Import both packages on Python 3.13 in the checks

*For someone who knows GitHub Actions.*

The packages accept Python 3.13 and 3.14, but the checks run on 3.14 only. Code that 3.14 accepts
can fail on 3.13 as soon as it is imported.

- **Where:** `.github/workflows/ci.yml`.
- **What:** one short Linux job that installs on Python 3.13, imports every module and runs
  `avk --help`. It needs no compiled formulas.
- **Done when:** the job takes a few minutes at most and fails if a module cannot be imported.

## 5. Try the first five minutes on a Mac

*For anyone with a Mac. No code needed to start.*

There are guides for [Windows](WINDOWS.md) and [Linux](LINUX.md), none for macOS, and the checks
do not run on it.

- **What:** follow [getting started](getting-started.md) in an empty folder. Note the times, the
  macOS version, the chip, and every step that is unclear or fails.
- **Done when:** your notes are in an issue. A short `docs/MACOS.md` is a welcome second step.
