# Check a product

Use this page when you build a product on AVK, or receive one from another team. `avk check-product`
values a run file in memory, tests how the product behaves, and compares it with figures that someone
calculated without AVK. It works for the built-in products and for your own.

```sh
avk demo generate book --product TERM --count 50
avk check-product book/valuation.json --figures figures.csv
```

## Give it independent figures

A product that behaves well can still be wrong. Figures from a spreadsheet, another system or a
calculation by hand are the part only you can supply.

```csv title="figures.csv"
Policy,Column,Step,Value,Tolerance
DEMO0,cashflows_be_premiums_BE,2,448.7734,0.0001
```

This one can be done by hand. DEMO0 pays 480 a year, and the premium is due at step 2. One month of
mortality at age 42 and the first-year lapse come before it, so the expected premium is
480 × (1 − 0.00071166)^(1/12) × (1 − 0.065) = 448.7734.

| Column | Meaning |
|---|---|
| `Column` | An output of the result file. `avk outputs dictionary` lists them. |
| `Step` | The projection step. 0 is the valuation date. |
| `Value` | The figure you calculated. |
| `Tolerance` | How far the result may be from it, as an amount. You state it; AVK assumes none. |
| `Policy` | Optional. A policy number. Without it, the figure is for the whole book. |
| `Case` | Optional. A case of the run file. Without it, the figure is for the base. |
| `Product` | Needed only when the run file has more than one product. |

## Read the result

The report for the example, shortened:

```text
Passed, and compared with independent figures.
TERM: 50 of 50 policies checked one by one
  passed       Base: Every value that a formula or a total uses is defined.
  passed       Base: Batches and threads do not change a result.
  passed       Base: The order of the policies does not change a policy.
  passed       Base: The independent figures agree.
```

Each case of the run file is checked as well as the base. Without figures the first line says so, and the
last check is `not checked`. The exit code is 0 when no check failed.

**Every value that a formula or a total uses is defined.** A lapse rate above 1, for example, has no
monthly equivalent. A formula that compares such a value with 0 finds it is not greater, and may treat it
as no lapse at all. The run then finishes with a reserve that looks normal. The check names the earliest
column, step and policy, which is where to look first. A ratio per policy may be undefined once no lives
are left, as long as nothing uses it. The check looks at whole columns. It cannot see an undefined step
inside one formula, for example a division by zero whose result is compared at once and gives 0.

**Batches, threads and order.** The results must be the same to the last bit however the policies are
grouped and ordered.

`--policies` sets how many policies are looked at one by one; it is 200 unless you say otherwise. The
figures always use the whole book. A figure for one policy is compared with the value that the run writes
for that policy, also where the book's figure is a ratio of totals. Use a small book that reaches every option of the product: young and
old policies, each payment frequency, the last month of a term.

## Deliver a product to another team

1. Show what changed against the template: [`avk compare-models`](comparing-models.md).
2. Prepare a small book with invented policies, and figures from an independent calculation.
3. Run `avk check-product` with both, and keep the output of `--json --out check.json`. A
   [review pack](../review-packs.md#the-product-check) of the same run can carry it.
4. Ask the other team to repeat step 3 on their computer. The kernel identity in the output must be the same.
5. Measure how long the setup took with [`avk journey`](../journey-times.md), and record the faults found
   after delivery.

## What it does not check

- That the method is right for your business, or that the figures you gave are right.
- The rules that refuse a wrong policy, and results that depend on which other policies are in the file.
- Runs with more than one economic path, stress capital and IFRS 17 runs.
