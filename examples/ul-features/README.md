# UNIT_LINKED feature example

Generate the seed-209 book from the project root.

```powershell
uv run --no-sync avk demo generate .tmp/ul-features --product UNIT_LINKED --count 20 --seed 209 --features
uv run --no-sync avk check .tmp/ul-features/valuation.json
uv run --no-sync avk run .tmp/ul-features/valuation.json
```

The generated book cycles through three variants.

| Variant | Feature | Valuation output |
|---|---|---|
| `ULIP_CHILD_PFB` | Remaining base premiums are funded after an eligible death | `DECREMENTS_DEATHS_PFB_BE`, `CASHFLOWS_FUNDED_PREMIUMS_BE` |
| `ULIP_SETTLEMENT` | 40% of maturing lives elect five annual instalments | `DECREMENTS_LIVES_SETTLEMENT_END_BE`, `CASHFLOWS_BENEFITS_UNIT_SETTLEMENT_INSTALMENT_BE` |
| `ULIP_PENSION` | Guaranteed vesting with 30% commuted for cash | `CASHFLOWS_VESTING_COMMUTATION_BE`, `CASHFLOWS_ANNUITY_PURCHASE_BE` |

The generator also writes `capital.json`, `measurement.json` and `rollforward.json`
for the same feature variants. See the [UNIT_LINKED product guide](../../docs/products/unit-linked.md)
for inputs and cashflow timing.
