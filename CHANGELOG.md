# Changelog

## Unreleased

- Speed up StressCapital without changing a number. Unless diagnostics are requested,
  each run compiles a kernel restricted to the capital sources and the columns they
  read, and projects several 1,024-policy blocks per call so every thread works. The
  10,000-policy demo capital run is about five times faster for UNIT_LINKED and four
  times faster for TERM. Its run record lists the restricted kernel's identity.
  Kernels now compile one parallel driver instead of two, which shortens a cold
  compile by about 13%.
- Generate correlated lognormal economic scenarios in valuation runs. Export them
  to supplied-scenario Parquet or build deterministic paths with `avk scenarios`.
- Summarize multi-path valuation aggregates with weighted means, percentiles and
  conditional tail expectations. Supplied scenario Parquet accepts optional path weights.
- Add a risk-neutral TVOG helper to `avk.api` and optional basis-specific dynamic
  surrender for UNIT_LINKED. Use `avk.api.ul_tvog` to compare step-0 MC PVFP, BEL
  and VIF with a matched certainty-equivalent valuation.
- Add the UNIT_LINKED input contract: policy table `policies_ul`, fund holdings
  companion table `policy_funds_ul`, fund universe, variant, charge-scale and
  regulatory-cap tables with formats `avk_ul_keyed_v1` and `avk_ul_year_key_v1`,
  validation before projection, model points in five fund slots, a skeleton
  Valuation product reporting opening funds, and an invented demo book.
- Add UNIT_LINKED compliance tools: `avk ul compliance` tests every variant against the
  reduction-in-yield caps at 4% and 8% gross, `avk ul additions` reports the residual
  additions that restore a breached cap per policy and policy year, and
  `avk ul illustration` writes a benefit illustration by policy year. The Python entry
  points are `avk.api.ul_compliance`, `ul_residual_additions` and `ul_illustration`.
  Valuation credits the as-sold 4% RIY schedule from the sixth anniversary, with
  matching outgo from the general fund. Benefit illustrations reject policies
  with top-ups enabled, a fund strategy or a highest-NAV guarantee.
- Value UNIT_LINKED business on reserving, best-estimate and market-consistent
  bases: units in five fund slots with active, discontinued (DPF) and reduced
  paid-up states, charges, additions and guarantees. The general fund carries
  commission, expenses and interest. The general fund reserve has its zero and
  mortality-charge floors and a revival provision. The best-estimate profit
  signature has unit and non-unit segments. Solvency capital and MCEV (PVFP,
  frictional cost, CRNHR, VIF, BEL) complete the valuation. Add the final
  UNIT_LINKED output schema and saved 10,000-policy valuation results.
  The demo capital factors are IRDAI's linked-life values: 0.8% of reserves and 0.2%
  of the sum at risk without an investment guarantee, and 1.8% and 0.2% with one.
  A policy with an enabled highest-NAV holding uses the guarantee factors. The
  UNIT_LINKED cost of capital nets the interest on capital of the profit transfer and
  then tax. The reserving-adequacy check compares with the best-estimate liability.
  The general fund pays loyalty, booster and guaranteed additions at the start of the
  month, as the units receive them before that month's growth. A policy whose term ends
  in the valuation month earns its funds' return less the fund management charge until
  it settles at the end of projection month 1.
- Add UNIT_LINKED StressCapital settings and a teaching preset for life and market
  risks, measured on the market-consistent general fund liability.
- Add UNIT_LINKED IFRS 17 measurement and roll-forward under the variable fee
  approach, with issue-state recognition, risk adjustment on non-financial
  risks and release of CSM on fund-value coverage units.
- Add UNIT_LINKED top-ups, lifecycle and systematic transfer fund strategies,
  and a highest-NAV maturity guarantee.
- Add UNIT_LINKED premium funding after eligible deaths, maturity settlement in
  instalments, and pension vesting with a cash and annuity purchase split. Run
  `avk demo generate --product UNIT_LINKED --features` to exercise the three variants.
  Existing variant packs need the eight explicit feature fields with their off settings.
- `python -m avk.testing.demo --products` captures saved results for chosen products.
  Use `--modes` to limit the capture to selected run modes.
- Let a product factory name companion policy tables that the run reads once,
  validates and gives to the model-point adapter; existing products declare none.
- Allow a 1e-10 percentage-point floor in parity checks for percentage-change rate columns.
- Document Windows long paths and check that repository file paths stay within 140 characters.
- Parity checks compare identifier and text columns as written, so CSV policy numbers
  `001` and `1` differ. Coverage-unit columns under any prefix, such as
  `IFRS17_pv_coverage_units`, are counts and never use the monetary floor.
- A rejected run-file value, such as a password in a connection, no longer appears in
  the raised error, the command-line message, `error.log` or `run_record.json`. Errors
  name the field and the reason. A failed record keeps the run file's fingerprint and
  no settings.
- CSV policy books keep policy numbers exactly as written, as Parquet books do. `0001`
  and `1` are two policies, and `000123` is reported as `000123` in every output.
  Companion and roll-forward tables are joined on the same text.
- Supplied scenario files must hold a finite number greater than -1 for every rate,
  scenario and month. A rate of -1 previously passed preflight and gave an infinite
  BEL; Booleans were read as 1. Check and run now both reject such a file and name
  the file, variable, scenario and month.
- TERM and rider books reject a premium payment term or policy term that is not a whole
  number of years. A 2.75-year premium payment term was silently charged as 2 years,
  and a 2.7-year policy term never matured.
- `avk ul illustration` rejects UNIT_LINKED policies with premium funding, maturity
  settlement or the pension variant, as it already rejected top-ups, strategies and
  highest-NAV guarantees. It illustrated them as plain policies, for example showing a
  surrender value for a pension policy after lock-in. Compliance and residual additions
  are unaffected: their RIY basis excludes risk charges and ends at maturity.
- CREDIT_LIFE opens each loan at its balance after every elapsed repayment, whatever the
  projection horizon. A loan 25 months into repayment opened at 89,000 instead of
  75,000 in a one-year projection. Saved results do not move: no demo loan is older
  than its run's horizon.
- IFRS 17 measurement and roll-forward aggregate tables, including the opening and
  prior-assumption snapshots, report the per-policy reserve and BEL columns
  (`cashflows_gross_reserve_pp_reserving`, `cashflows_net_reserve_pp_reserving`,
  `MCEV_bel_pp_BE`, `MCEV_ifrs_bel_pp_BE`) as book ratios, as ordinary valuation does.
  They were sums of the policies' own ratios, so duplicating a book doubled them.
  This moves those four columns in the saved measurement and roll-forward tables of
  TERM, CREDIT_LIFE and the three riders.

## 0.1.0

- Value five life insurance product families: term life, accidental death
  rider, critical illness rider, disability rider, and credit life.
- Run base valuations, what-if cases, stress capital, and IFRS 17 General
  Measurement Model (GMM) measurement and roll-forward.
- Validate books with `avk check`, project them with `avk run`, and generate
  invented examples with `avk demo generate`. The Python API is under `avk.api`.
- Read CSV and Parquet policy books and extend the available assumption-table
  formats with Python entry points. Run records, status and logs accompany
  the projection output.
- Use Python 3.13 or 3.14 on [Windows](docs/WINDOWS.md) or [Linux](docs/LINUX.md).
  Review the [known output conventions](docs/output-conventions.md) for timing,
  cashflow signs, reserves and ratios before using the results.
