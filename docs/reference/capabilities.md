# Product capabilities

Generated from the product factories' declared capabilities; do not edit.
Run `avk capabilities` or `avk.api.capabilities()` to see the declared modes.
`Cases` covers Valuation or Sensitivities with cases. For United States products,
the tables also show statutory reserves and [US GAAP](../us-gaap.md).
The [capability manifest](../capability-manifest.md) covers Solvency II,
including participating guarantees, and the optional section 7702 death benefit.
Use `avk check` to check the settings for your book.

## DEFERRED_ANNUITY

| Run mode | reserving | be |
|---|---|---|
| Valuation | yes | yes |
| Cases | yes | yes |
| StressCapital | no | no |
| IFRS17 | no | no |
| IFRS17 roll-forward | no | no |

## IMMEDIATE_ANNUITY

| Run mode | reserving | be |
|---|---|---|
| Valuation | yes | yes |
| Cases | yes | yes |
| StressCapital | no | no |
| IFRS17 | no | no |
| IFRS17 roll-forward | no | no |

## NONPAR_SAVINGS

| Run mode | reserving | be |
|---|---|---|
| Valuation | yes | yes |
| Cases | yes | yes |
| StressCapital | no | no |
| IFRS17 | no | no |
| IFRS17 roll-forward | no | no |

## UNIVERSAL_LIFE

| Run mode | reserving | be |
|---|---|---|
| Valuation | yes | yes |
| Cases | yes | yes |
| StressCapital | no | no |
| IFRS17 | no | no |
| IFRS17 roll-forward | no | no |

## US_FIXED_ANNUITY

| Run mode | reserving | be |
|---|---|---|
| Valuation | yes | yes |
| Cases | yes | yes |
| StressCapital | no | no |
| IFRS17 | no | no |
| IFRS17 roll-forward | no | no |
| USAnnuityReserves | yes | no |
| USGAAP | no | yes |

## US_INCOME_ANNUITY

| Run mode | reserving | be |
|---|---|---|
| Valuation | yes | yes |
| Cases | yes | yes |
| StressCapital | no | no |
| IFRS17 | no | no |
| IFRS17 roll-forward | no | no |
| USAnnuityReserves | yes | no |
| USGAAP | no | yes |

## US_TERM

| Run mode | reserving | be |
|---|---|---|
| Valuation | yes | yes |
| Cases | yes | yes |
| StressCapital | no | no |
| IFRS17 | no | no |
| IFRS17 roll-forward | no | no |
| USReserves | yes | no |
| USGAAP | no | yes |

## US_UNIVERSAL_LIFE

| Run mode | reserving | be |
|---|---|---|
| Valuation | yes | yes |
| Cases | yes | yes |
| StressCapital | no | no |
| IFRS17 | no | no |
| IFRS17 roll-forward | no | no |
| USReserves | yes | no |
| USGAAP | no | yes |

## US_WHOLE_LIFE

| Run mode | reserving | be |
|---|---|---|
| Valuation | yes | yes |
| Cases | yes | yes |
| StressCapital | no | no |
| IFRS17 | no | no |
| IFRS17 roll-forward | no | no |
| USReserves | yes | no |
| USGAAP | no | yes |

Products without a declaration keep their own run-type checks: `ACCIDENTAL_DEATH_RIDER`, `CREDIT_LIFE`, `CRITICAL_ILLNESS_RIDER`, `DISABILITY_RIDER`, `PARTICIPATING`, `TERM`, `UNIT_LINKED`.
