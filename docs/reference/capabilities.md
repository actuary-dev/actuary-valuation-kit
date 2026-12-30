# Product capabilities

Generated from the product factories' declared capabilities; do not edit.
Run with `avk capabilities` or `avk.api.capabilities()`. A run mode is
`Valuation`, `Cases` (Valuation or Sensitivities with `Cases`), `StressCapital`,
`IFRS17` or `IFRS17 roll-forward`. A declared product fails during `check`, before
any input is read, for a mode it does not support.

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
