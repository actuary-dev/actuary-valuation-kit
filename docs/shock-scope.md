# Shock scope

Run `avk shock-scope RUN_FILE` on a single-path Valuation or Sensitivities run file with
named cases. Use `--case NAME` to select one case and `--root DIR` to resolve relative inputs.
Use `--output DIR` to write `shock_scope.csv` and `shock_scope.json`. The JSON also includes
the warnings and definitions. Python callers can use `avk.api.shock_scope`.
AVK refuses destinations that resolve to an input file.

The report projects each shock on its own against the base. A case with both mortality and
interest shocks produces separate comparisons. A mass lapse is reported separately as
`mass_lapse`. Case overrides are outside this report.

## Reading the rows

For declared rate channels, rows show best-estimate results by product, case, shock, direct
or ceded side, and rate source. Flat or table identifies the rate used on that side. Ceded
credit life mortality uses a table even for policies with a flat direct rate.

- **Policies** counts policies with at least one eligible month. An eligible month is in the
  shock window, after month zero and after the policy's start, and has positive per-policy
  exposure times opening expected lives on the base projection.
- **Affected policies** counts those whose rate differs from the base in any eligible month.
  For example, a rate already at its cap can stay unchanged when multiplied by a factor
  above one. The check uses the rate column the shock enters, which some formulas express
  as an annual rate before converting it to a monthly decrement.
- **Amount at risk years** sums base exposure times base opening expected lives across eligible
  months and divides by 12. Direct exposure uses sum assured, including for lapse. Direct
  rider morbidity uses the benefit before retention, including waiver cover where applicable.
  Ceded exposure uses ceded sum assured.
- **Affected amount at risk years** uses just the eligible months with a rate change.
  **Affected share** divides that amount by all eligible amount at risk years and is blank
  when there is no eligible exposure.
- **Effect base**, **effect shocked** and **effect change** compare cashflows or decrements
  summed over the same eligible months for the rate source. Each effect measure gets its
  own row with the same counts and exposure. Read the exposure once per side and source.

A side can have no affected policies and still show an effect change: when the shock moves only
the other side's rates, fewer or more lives reach the later months. A cashflow that is undefined
for some policies, for example because a loaded rate exceeds one, counts as zero in the totals,
and a warning gives the number of these policies.

For shocks without a declared rate channel, the row shows `all` for both side and rate source.
The denominator is all policies and the affected count is the number with any change in the
product's step-1 headline measures. Exposure and effect amounts are blank. This comparison
looks only at step 1.

A shock with a multiplier of 1 and an addition of 0 in every window has zero affected
policies. The reported exposure still reflects the months the shock covers.

## Credit life example

In the saved 10,000-policy demo, every direct credit life mortality rate is flat. With a
mortality multiplier of 1.15, direct best-estimate deaths and death benefits are unchanged.
The step-1 reinsurance premium increases from 23,711.28 to 27,269.81 because ceded mortality
is based on a separate table. Shock scope calls out the exposed flat policies on the direct
side and the difference in reach on the ceded side.

This is intended. The flat direct rate is a prescribed rate, not an estimate of deaths, so a
mortality shock does not move it. For a flat-rate policy, the mortality and life catastrophe
stresses therefore change only the ceded premiums, not deaths, death benefits or recoveries.
Policies whose direct mortality comes from the table do follow the shock.
