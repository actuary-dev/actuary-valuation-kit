# Immediate annuity (IMMEDIATE_ANNUITY)

IMMEDIATE_ANNUITY values single-premium immediate annuities in payment on one life. Each
policy pays a level monthly income while the annuitant lives, up to a terminal age. An
optional guarantee pays the first months of income whether or not the annuitant lives:
after a death within the guarantee the beneficiary receives the remaining guaranteed
payments. The single premium and the initial expense were paid before the valuation date
and are not projected.

`Valuation` reports the contract states, payments, expenses and reserves monthly on two
bases, with each policy's reserve at the valuation date. `Valuation` and `Sensitivities`
with `Cases` compare reserves under mortality, expense, inflation and interest shocks.
Other run types are rejected before any input is read: see
[capabilities](#capabilities).

Run the invented demo:

```powershell
uv run avk demo generate "$HOME\avk-work\demo-annuity" --product IMMEDIATE_ANNUITY --count 10000 --seed 209
uv run avk check "$HOME\avk-work\demo-annuity\valuation.json"
uv run avk run "$HOME\avk-work\demo-annuity\valuation.json"
uv run avk run "$HOME\avk-work\demo-annuity\cases.json"
```

The bases are `reserving` and `be` (best estimate). Output columns end in `_reserving`
and `_BE`.

## Policy table `policies_immediate_annuity`

One row per policy. Every column below is required and no value is defaulted. Other
columns (the demo book's `Single Premium`, for example) are carried but not read.

| Column | Type and rule |
|---|---|
| Policy Number | Nonblank text, unique |
| Product Code or Product_Code | Optional. Use `IMMEDIATE_ANNUITY` when present |
| Policy Start Date | date, not after the valuation date |
| Age at Policy Start | Whole years at the start date, at or above the first age of `annuitant_mortality` |
| Gender | `M`, `F`, `Male` or `Female` |
| Monthly Income | amount above 0, at most two decimal places |
| Guarantee Period (Months) | Nonnegative whole months, 0 for no guarantee |
| Payment Timing | `Arrears` (end of each month) or `Advance` (start of each month) |
| Annuitant Status | `Alive`, or `Deceased` when the annuitant has died within the guarantee |

## Timing and the contract

- **Months in force**: calendar months from the start month to the valuation month,
  counting both: 1 for a policy that started in the valuation month. Step `t` of the
  projection is policy month `months in force + t`.
- **Payments**: one payment for each policy month. In arrears it is paid at the end of
  the month; in advance at its start (the first at issue). The payment for the month
  holding the valuation date has been made, so the first future payment is step 1.
- **Guarantee**: the payments of policy months 1 to `Guarantee Period (Months)` are paid
  whether or not the annuitant lives. A death in month `m` of the guarantee leaves the
  remaining guaranteed payments to the beneficiary; in arrears the payment for month `m`
  itself is one of them.
- **Terminal age**: age is the entry age plus completed policy years. Payments to a living
  annuitant stop at the terminal age `annuity_terminal_age` (demo 110): the annuitant
  leaves at the end of policy month `(terminal age - entry age) x 12`, after that
  month's arrears payment. A guarantee still running then continues to the beneficiary.
- **Rounding**: none in the projection. Expected payments and reserves are exact
  products of the stated income and probabilities; the policy's income is stated to the
  cent.
- **Expenses**: a maintenance expense of `expense_per_payment` for each payment made,
  paid with it, inflated at `Inflation` from the valuation date. Guaranteed payments to a
  beneficiary bear it too. Nothing else is projected.

### States

| Output | Meaning |
|---|---|
| `annuitants_begin`, `annuitants_end` | annuitants alive at the start and end of the month |
| `deaths`, `terminal_exits` | annuitants leaving by death and at the terminal age |
| `guarantee_begin`, `guarantee_end` | contracts paying only the guarantee |
| `contract_exits` | contracts with no payment left after the month |
| `in_force_end` | contracts with payments to come: `annuitants_end + guarantee_end` |
| `paid_lives` | contracts paid the month's payment |

`annuitants_begin + guarantee_begin - contract_exits = in_force_end` every month.

## Bases

| Item | `reserving` | `be` |
|---|---|---|
| Mortality | `annuitant_mortality` x (1 + `prudent_margin_mortality`) | `annuitant_mortality` |
| Expenses | `expense_per_payment` x (1 + `prudent_margin_expense`) | `expense_per_payment` |
| Discount | `VROI` of `interest_rates` | `Reference Forward Rates` of `interest_rates` |

Annual mortality converts to monthly as `1 - (1 - q) ** (1/12)`. The prudent mortality
margin of an annuity is negative (demo -10%): lighter mortality is the prudent direction.
Rates are probabilities, clipped to [0, 1] after the margin. Annual curves convert to
monthly rates as `(1 + r) ** (1/12) - 1`; step `t` uses the curve's month `t - 1`.

## Reserves

The reserve is the present value of the payments and expenses still to come. A
start-of-month (advance) cashflow is carried to the month's end with a month's interest,
shown as a negative `interest_on_cashflows`; then, as for every product,
`pv(t) = (pv(t + 1) + net cashflow(t)) / (1 + i(t))`. `CASHFLOWS_RESERVE_*` at step 0 is
the value at the valuation date and is not masked. `CASHFLOWS_RESERVE_PP_*` in the
aggregate file is the book ratio `reserve / in_force_end`. The seriatim file holds each
policy's reserve at the valuation date on both bases and its monthly income.

Example: a contract with twelve guaranteed payments of 100 in arrears left has a reserve
of 1,200 at zero interest and `100 x (1 - (1 + i) ** -12) / i` at a flat monthly rate
`i`, before expenses.

## Inputs

| Logical table | Format | Content |
|---|---|---|
| `policies_immediate_annuity` | CSV or Parquet | the policy table above |
| `annuitant_mortality` | `avk_mortality_v1` | annual rates by age for fields `male` and `female`; ages above the last clamp |
| `interest_rates` | `avk_curves_v1` | `roi`, `vroi` and `reference_forward_rates` by year |
| `product_parameters` | `avk_parameters_v1` | the `IMMEDIATE_ANNUITY` column below |

| Parameter | Demo | Meaning |
|---|---|---|
| `annuity_terminal_age` | 110 | whole age at which payments to a living annuitant stop |
| `expense_per_payment` | 2.5 | maintenance expense of one payment at the valuation date |
| `Inflation` | 0.025 | annual expense inflation |
| `prudent_margin_mortality` | -0.10 | reserving mortality margin |
| `prudent_margin_expense` | 0.10 | reserving expense margin |

## Validation

Before projection the run rejects, with a message naming the column and the first data
row: missing columns, missing or duplicate Policy Numbers, labels outside the lists
above, non-numeric values, fractional ages or guarantees, an income of 0 or with more than
two decimals, a negative guarantee, a start date after the valuation date, a `Deceased`
annuitant without a guaranteed payment after the valuation date, an entry age below the
mortality table, a living annuitant who has reached the terminal age, a terminal age
that is not a whole age, and a `Projection_Term` too short to reach any policy's last
possible payment (the message gives the years needed). Cases may shock mortality,
expenses, inflation and interest; a lapse or morbidity shock is rejected.

## Capabilities

`avk capabilities IMMEDIATE_ANNUITY` (or `avk.api.capabilities()`) prints the matrix:

| Run mode | reserving | be |
|---|---|---|
| Valuation | yes | yes |
| Cases (Valuation or Sensitivities with `Cases`) | yes | yes |
| StressCapital | no | no |
| IFRS17 | no | no |
| IFRS17 roll-forward | no | no |

A run asking for an unsupported mode fails during `check` with
`IMMEDIATE_ANNUITY does not support StressCapital; it supports Valuation, Cases`.
Capital and IFRS 17 measurement of longevity business need contracts of their own first.

## Checks

`tests/immediate_annuity` values every policy of a demo book and a set of edge policies
with an independent plain-Python calculator that sums payment x probability x discount
factor (probability 1 for a guaranteed payment), on both bases and for the book. It also
checks the twelve-payment example above, certain deaths just before and after the end of
the guarantee for both timings, that lighter mortality never lowers a reserve (and raises
it where a payment after the guarantee depends on survival), the monthly reconciliation
of the states, every capability cell and every validation rule.
