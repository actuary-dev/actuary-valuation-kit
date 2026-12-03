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
| `ULIP_CHILD_PFB` | Remaining base premiums are funded after an eligible death | `decrements_deaths_pfb_BE`, `cashflows_funded_premiums_BE` |
| `ULIP_SETTLEMENT` | 40% of maturing lives elect five annual instalments | `decrements_lives_settlement_end_BE`, `cashflows_benefits_unit_settlement_instalment_BE` |
| `ULIP_PENSION` | Guaranteed vesting with 30% commuted for cash | `cashflows_vesting_commutation_BE`, `cashflows_annuity_purchase_BE` |

The generator also writes `capital.json`, `measurement.json` and `rollforward.json`
for the same feature variants. See the [UNIT_LINKED product guide](../../docs/products/unit-linked.md)
for inputs and cashflow timing.
