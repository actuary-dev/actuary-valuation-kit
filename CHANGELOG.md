# Changelog

## Unreleased

- Add Valuation Studio (`avk-studio`, `ui` extra): a local web front end for
  every run type. It edits run settings, valuation date, cases, stresses and
  IFRS 17 options, product parameters and feature tables, assumption tables,
  factors and model points; runs Valuation, Sensitivities, StressCapital and
  IFRS 17; shows headlines, case impacts, IFRS 17 groups and roll-forwards,
  charts and every output table; compares runs; and writes Excel replica
  workbooks for selected model points, reconciled with the run's seriatim
  results. Each run is composed as an ordinary run file in its own folder, so
  it repeats with `avk run`. `avk.api` adds `catalog`, `describe_run` and
  `read_input` to describe products, run files and their input tables.

- On Windows, a program reading `run_status.json` or `run_record.json` while
  a run updates them no longer fails the run: AVK retries the replacement for
  about a second.

- Add `avk replicate`: an Excel workbook that recalculates a product's valuation
  projection for a testbed of up to 50 policies, one selected policy at a time,
  on one scenario path. Every projection cell is a formula translated from the
  product's compiled formulas (`avk.model.emit.excel`), so the workbook follows
  any change to AVK. A Checks sheet compares every column and month with AVK's
  own values; `--verify excel` recalculates in Microsoft Excel and
  `--verify offline` without it. Writing workbooks needs the `excel` extra.

- Add optional PARTICIPATING best-estimate bonus declarations and dynamic
  lapses. The actions feed scenario guarantee costs and TVOG, IFRS 17 and
  stress capital. Both switches default to 0 in the standard demo. An
  eight-path example compares the original and dynamic projections. Dynamic
  multi-path valuations export year-end declarations and bonus stocks,
  anniversary experience and annual lapse multipliers in
  `PARTICIPATING_actions.csv`.

- Add PARTICIPATING IFRS 17 variable fee measurement and nine-stress capital
  with mortality, discontinuance, expense, equity and interest modules.
  StressCapital can export per-policy non-financial and non-hedgeable capital
  to drive the risk adjustment and CRNHR in a subsequent run. Add the
  10,000-policy measurement and capital reference tables and six opening
  IFRS 17 fields to the participating valuation seriatim table.

- Price the invented PARTICIPATING sum assured from modal premiums, expenses,
  mortality and bonus benefits. Align opening asset shares with the cost of
  cover and calibrate the bonus basis. On the seeded central run, 93.77% of
  premium-paying maturity payout weight meets P10. Refresh the two
  PARTICIPATING saved valuation tables.

- Add the PARTICIPATING scenario library, maturity supportability, scenario
  costs and both undiscounted and discounted TVOG. Add bonus-rate calibration
  and the payout-ratio sensitivity grid.

- Value PARTICIPATING cashflows, floored gross premium reserves, the fund and
  estate, capital, tax and shareholder profit. Report traditional VIF and MCEV
  before TVOG, with monthly valuation layers and opening policy values.

- Project PARTICIPATING bonus, decrements, reduced paid-up stock, guarantee costs,
  surrender values and asset shares on reserving, best-estimate and market-consistent
  bases. The engine grids are available in projection diagnostics.

- Add the PARTICIPATING input contract: policy table `policies_par`, variant, bonus-rate,
  regulation, fund-mix, bonus-scale, GSV-scale and declared-rate tables (new format
  `avk_calendar_key_v1`), fund and spot curves, the scenario variables `par_fund_return`
  and `expense_inflation_add`, validation of every eligibility and status rule before
  projection, model points, the `ParticipatingProduct` family ports and an
  invented demo basis and book.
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
  `001` and `1` differ. Two typed numeric columns still compare by value, so an integer
  code `1` matches `1.0`. Coverage-unit columns under any prefix, such as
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
