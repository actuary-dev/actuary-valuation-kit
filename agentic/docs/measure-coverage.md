# Measure coverage by product

Which semantic measures each product has, by basis, and why some bases have none (plan
sections 5, 6.2, 7, 9 and 14). The registry itself is `src/avk_agents/semantic/measures.yaml`.

## Measures by product and basis

The valuation measures use the reported row at step 1. Immediate and deferred annuities use
their valuation-instant present values at step 0. Participating valuation headlines use step 1.
Its seriatim opening amounts, native case impacts and StressCapital headline use step 0.
Immediate annuity's existing entries are exercised by the expanded saved-run tests and its
new golden question.

| Product | Statutory or reserving | Best estimate | Market-consistent | IFRS 17 | Capital and technical provisions |
| --- | --- | --- | --- | --- | --- |
| TERM | Gross and net held reserve per policy. Gross and net unfloored discounted reserve amounts | Held net book reserve on BE lives, MCEV BEL on the BE basis, required solvency capital stock | — | GMM | StressCapital and illustrative TP |
| CREDIT_LIFE | Same held ratios and unfloored amounts as TERM, plus the surrender value floor candidate | Same BE measures as TERM | — | GMM | StressCapital and illustrative TP |
| ACCIDENTAL_DEATH_RIDER | Gross and net held reserve per policy, gross and net unfloored amounts, unearned premium reserve floor candidate | Same BE measures as TERM | — | GMM | StressCapital and illustrative TP |
| CRITICAL_ILLNESS_RIDER | Gross and net held reserve per policy, gross and net unfloored amounts, unearned premium reserve floor candidate | Same BE measures as TERM | — | GMM | StressCapital and illustrative TP |
| DISABILITY_RIDER | Gross and net held reserve per policy, gross and net unfloored amounts, unearned premium reserve floor candidate | Same BE measures as TERM | — | GMM | StressCapital and illustrative TP |
| UNIT_LINKED | Total, unit, non-unit, general fund held, unfloored and floor amounts, revival provision, floor bite and total per policy | Held reserve on BE eligible lives, sum at risk, maturity top-up and minimum-rate guarantee outgo series | BEL, general-fund BEL, VIF and PVFP | VFA | StressCapital with interest and equity risks |
| PARTICIPATING | Held reserve, unfloored gross premium valuation, floor adjustment and held reserve per policy | Prospective liability and required solvency margin | Prospective liability, PVFP, adjusted net worth, VIF and embedded value before TVOG | VFA | StressCapital with directional interest and equity risks |
| UNIVERSAL_LIFE | Gross and net held reserve per policy | Held reserve, gross reserve per policy, MCEV BEL and PVFP on the BE basis, required solvency capital stock, account balances and ledger movements | — | — | — |
| NONPAR_SAVINGS | Gross and net held reserve per policy | Held reserve, gross reserve per policy, MCEV BEL and PVFP on the BE basis, required solvency capital stock, account balances and ledger movements | — | — | — |
| DEFERRED_ANNUITY | Total reserve, deferral and payout reserves, and total per contract | Total reserve, deferral and payout reserves, total per contract, account balances and ledger movements | — | — | — |
| IMMEDIATE_ANNUITY | Reserve and reserve per contract | Reserve and reserve per contract | — | — | — |
| US_TERM | Net premium reserve | Gross premium value | — | — | United States statutory reserves |
| US_WHOLE_LIFE | Net premium reserve | Gross premium value | — | — | United States statutory reserves |
| US_UNIVERSAL_LIFE | Net premium reserve | Held reserve, best-estimate basis | — | — | United States statutory reserves |
| US_FIXED_ANNUITY | Formula reserve | Own-assumption value | — | — | — |
| US_INCOME_ANNUITY | Formula reserve | Own-assumption value | — | — | — |

- **IFRS 17** covers current and locked BEL and RA, CSM at recognition, closing CSM when the
  roll-forward is present, and the CSM, loss component, reinsurance CSM and loss recovery
  component bridges. Measurement supplies current BEL and RA through the existing group-table
  fallback.
- **StressCapital** covers total, diversified and operational risk capital and the
  cost-of-capital risk margin proxy. It uses step 0 for PARTICIPATING and step 1 for the other
  supported products.
- **Illustrative TP** covers gross best estimate, reinsurance recoverables, risk margin, gross
  technical provisions and net technical provisions. Each amount selects its writer-declared
  `Item` within the product's rows. Gross provisions are gross best estimate plus margin.
  Net provisions subtract reinsurance recoverables. The calculation excludes the
  `All`/`Total` row to avoid double counting.

- **United States statutory reserves** cover the deterministic, stochastic and minimum reserve of
  `us_reserves.csv`. Each amount selects its `Item` within the product's rows. The valuation
  date is step 0 for these products. US universal life uses step 0 for the net premium reserve
  and step 1 for the held reserve on the best-estimate basis.

## Availability limits

- TERM, CREDIT_LIFE, the three riders, UNIVERSAL_LIFE and NONPAR_SAVINGS publish held
  reserving-basis gross and net as book ratios. The aggregate tables omit the directly reported
  held reserving-basis amounts and their named eligible-lives denominators. For the
  protection products the unfloored reserve is separately available as a signed amount.
  Credit life's unearned-premium floor lacks an exported reserve component column.
- Only UNIT_LINKED and PARTICIPATING declare a market-consistent valuation basis. The
  protection and account-based products with MCEV BEL on their BE basis retain that basis label.
  Participating TVOG and supportability require optional multi-path scenario output. The
  valuation registry covers the market-consistent figures available before TVOG.
- UNIVERSAL_LIFE, NONPAR_SAVINGS, DEFERRED_ANNUITY and IMMEDIATE_ANNUITY support Valuation
  and Sensitivities. They have no IFRS 17, StressCapital or TechnicalProvisions run modes.
  The required capital stock where published remains a valuation measure.
- US_TERM, US_WHOLE_LIFE and US_UNIVERSAL_LIFE support Valuation, Sensitivities and USReserves.
  US_FIXED_ANNUITY and US_INCOME_ANNUITY support Valuation, Sensitivities and USAnnuityReserves.
  An engine test reads their results, including the reserves held in `us_reserves.csv`.
- SolvencyII runs have no measures yet.
- UNIT_LINKED and PARTICIPATING have StressCapital without TechnicalProvisions.
  Technical provisions based on a separate book-level projection are unavailable for those
  products. The cost-of-capital PV is available as a proxy. The TP run uses a run-defined
  illustrative calibration. The capital-path table's
  `All`/`Pooled` amounts combine products and groups. The product-level capital measures
  use StressCapital.
- The saved Participating demo has IFRS 17 measurement but lacks a saved roll-forward and
  Cases run. The saved demo tree has no TechnicalProvisions runs for any product. The marked
  engine checks now include ingesting those outputs for each of the five eligible products,
  verifying all five scalar amounts and both provision identities.
- The offline world provides explicit valuation pairs for TERM, CREDIT_LIFE,
  CRITICAL_ILLNESS_RIDER, PARTICIPATING and IMMEDIATE_ANNUITY. The two other riders have saved-table
  parity coverage. The world uses its unit-linked book for unscoped walkthroughs. The
  auxiliary books carry no invented seriatim, stress or IFRS evidence.

## Verification approach

Product and run support was checked against `avk.api.capabilities()` and the
`compile(listing=True)` listings for all 11 products. The projection measures were checked
against aggregate output columns in `avk.api.output_dictionary()` for each supported product
and applicable run type. That API enumerates formula output columns. The validation for
writer-generated StressCapital, IFRS group and IFRS roll-forward tables uses saved tables.
TechnicalProvisions uses the documented writer layout, an engine-free ingestion test and
the opt-in engine checks.

Each product's saved-run test uses the public data service and the engine's value tolerance.
The hand calculation reads the aggregate reserve or published book ratio at its documented
step. It makes no projection. A separate TERM explorer test checks both bases against
opening and closing fixture values, and checks that movement cites both observations.

The two official TERM valuations from the demo workspace were copied into a temporary
catalogue for an engine-free HTTP check. The observed opening, closing and movement were
297.88, 353.78 and +55.90 per policy on the reserving basis, and 114,606.51, 176,877.95
and +62,271.43 for the BE held book reserve. The demo workspace served as a read-only source.

The world evaluation met all thresholds. Expectations passed for 22 of 22 examples,
including all five additions. Numeric fidelity and traceability each passed 170 of 170
checks. The read-only median was 0.3 seconds across 10 examples.
