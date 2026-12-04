# PAR P2b: cashflows, reserve, par fund and estate, capital, profit, MCEV, outputs and saved results — implementation plan

> **For agentic workers:** implement this plan task by task, test first, inline (no
> sub-agents). Steps use checkbox (`- [ ]`) syntax for tracking. Codex: leave changes
> uncommitted; the orchestrator commits after review. Claude: commit on your branch at
> every green task.

**Goal:** The PARTICIPATING Valuation run produces the full valuation: per-basis cashflows
with the start and end of month timing split and the liability by two algorithms; the gross
premium valuation reserve with its floors on the reserving basis; the participating fund,
the per-policy estate, the surplus arising and its analysis; the solvency margin, capital,
profit, tax with loss carry-forward, contingency appropriation, distributable profit and the
traditional value of in force; the market-consistent embedded value without TVOG (PVFP,
frictional cost, CRNHR, VIF, MCEV, the capital identity and the direct build). It writes
aggregate and seriatim outputs, has saved results at 10k awaiting approval, and documents
the product. Every column agrees with the oracle; every check of design section 6 owned by
these sheets is a test.

**Architecture:** Formula components in `src/avk/products/participating/`
(`cashflows.py`, `reserves.py`, `par_fund.py`, `capital.py`, `mcev.py`) composed into
`Participating`; `output_columns.py` and the factory's output schema; demo saved results
through `avk.testing.demo`. The ports of `ParticipatingProduct` (`premium_income`,
`acquisition_cost`, `expense_outgo`, `benefit_outgo`, `guaranteed_benefit`, `asset_share`)
are implemented here; `coverage_units` is P4's, and P2b gives it a placeholder that P4
overrides (decision 9).

**Tech stack:** Python 3.13, the AVK formula language, numba kernels, polars outputs, pytest,
uv.

**Spec:** design sections 5.11, 5.12, 5.13, 5.14 (TVOG excepted: P3), 5.17, 5.18 and 6. The
private column maps `colmap_CashflowsR.txt`, `colmap_CashflowsBE.txt`,
`colmap_CashflowsMC.txt`, `colmap_Reserve.txt`, `colmap_ParFund.txt`,
`colmap_Solvency.txt`, `colmap_MCEV.txt`, and the below-grid blocks of `Solvency.txt`,
`MCEV.txt`, `Reserve.txt` and `Checks.txt` in `C:\avkwt\_ref\par\dump\`. Read them; never
copy their text, headers or tags.

**Prerequisites:** P2a merged into `feature/participating`. Cut `par/p2b-valuation`. Read
`par-p2a-log.md` (the P1 name mapping, column names as built, parity maxima, open points).
Column names of P2a below are the P2a plan's; use the names as built.

## Assumptions about P1 (P1's names win; record the mapping)

As in the P2a plan, plus these product parameters (column `PARTICIPATING` of
`product_parameters`) or `par_regulation` / `par_fund_mix` fields. Add any that P1 lacks, in
P1's style, with a validation test:

| Meaning | Assumed name |
|---|---|
| Opening estate per policy: flat amount, and percentage of the valuation-date reserve | `opening_estate_flat`, `opening_estate_pct` |
| Contingency appropriation rate on post-tax profit | `contingency_rate` |
| Cost-of-capital rate for CRNHR and the IFRS 17 risk adjustment (the workbook uses one rate for both) | `ra_coc_rate` |
| Investment expense of the par fund (annual) | `par_investment_expense` |
| Non-hedgeable capital at step 1: flat amount per policy, and ratio to the step-1 driver | `nh_capital_flat`, `nh_capital_ratio` |
| Switches of design 5.13 | `estate_absorbs` (1 estate, 0 shareholder) |

`R_rsm_reserve_factor`, `R_rsm_sar_factor`, `R_control_level`, `R_shareholder_fraction`,
`R_policyholder_share` and `tax_rate`, `hurdle_rate`, `valuation_rate`,
`prudent_margin_expense`, `prudent_margin_inflation` are P2a's.

## Decisions (made here; record any deviation in the log)

1. **Per-basis cashflows are one set of columns** compiled on the three bases. Differences
   are bindings: the expense multiplier (reserving `1 + prudent_margin_expense`, be the
   `expense_mult` stress, mc 1), the expense inflation (reserving adds
   `prudent_margin_inflation`; be adds the stress and the scenario addition, as P2a's
   `as_inflation`; mc none), the discount rate (P2a `disc_rate`). Benefits read the basis's
   own P2a columns; the surrender benefit reads the basis's own `sv_pp`, which on the
   reserving basis is struck on the central path (design 5.3; workbook register item 5).
   The workbook's market-consistent cashflows ignore expense stresses while its
   market-consistent asset share takes them from best estimate; both are reproduced.
2. **Single-basis blocks compile once.** The reserve and the surplus analysis read the
   reserving basis, the par fund, solvency and profit read the best-estimate lives with the
   reserving reserve, MCEV reads `mc`: every such column reads its inputs with
   `at_basis(...)` and so compiles once (design note in `avk.model.compiler.bases`).
3. **The floored reserve rolls back the floored value.** `res_roll(t) = (res_held_if(t) +
   net_outgo_r(t)) / (1 + i_r(t))`, `res_raw_if(t) = nxt(res_roll, 0)`, the floored
   per-policy reserve is the maximum of the raw value and the floors, and the held in-force
   reserve is that times the reserving lives. One strongly connected component with `nxt`
   only; the floors are computed in earlier forward passes. The unfloored value is the
   reserving liability by plain recursion.
4. **Step-0 results by backward sums.** Present values the workbook reports at the
   valuation date as sums of discounted flows are kernel columns
   `x_from(t) = flow(t) x v(t) + nxt(x_from, 0)`, reported as `x(t) = nxt(x_from, 0) / v(t)`:
   the value at the end of month t of the flows after t, which at step 0 is the workbook's
   sum. Flows at step 0 are nil.
5. **The per-policy estate** opens at `opening_estate_flat + opening_estate_pct x
   res_held_if(0)` and rolls forward at the fund's after-tax return less the amounts the
   asset share does not cover (P2a `as_estate_absorbs`, best-estimate path). Portfolio
   estate is the sum over policies. P7 holds per policy and in aggregate; P9 (estate never
   negative) is reported on the aggregate and per policy, never failed on a policy.
6. **`estate_absorbs`.** The workbook's switch is not wired into its grid (the PO log
   confirms no live formula depends on it); with the shipped
   value (1, the estate bears the cost) the kernel reproduces the workbook. With 0 the
   guarantee part of the maturity cost, `maturity x q_mat x max(0, guarantee - asset share)`
   per policy in force (best estimate), moves from the estate to the shareholder: the estate
   no longer deducts it, the shareholder pays it into the fund (fund assets rise by it, so
   P7 still holds), and the profit before tax falls by it. The market-consistent analogue
   on the mc path enters the MCEV transfer flow the same way. Tested by hand; no workbook
   parity.
7. **Capital at step 1 for the CRNHR run-off.** The workbook scales an imported
   non-hedgeable requirement by the driver `(reserve + floored sum at risk) x lives`
   normalised at step 1. The kernel uses `nh_capital_flat + nh_capital_ratio x driver(1)`:
   the workbook's convention is a flat amount (ratio 0); the public demo uses a ratio (flat
   0). The stress-based per-policy requirement is P4's StressCapital output; feeding it back
   into the valuation is a question below. The workbook's stored CRNHR differs from its live
   formula (PO log); the live formula is the reference, and parity uses the ratio form of
   Task 7.
8. **TVOG is P3's.** P2b's `vif_mc` and `mcev` exclude it and are named so in the outputs
   (`vif_before_tvog`, `mcev_before_tvog`). P3 adds the TVOG and the after-TVOG figures at
   run level. The workbook's live VIF deducts TVOG once; its stored VIF deducts it twice
   (PO log). The live value is the reference.
9. **`coverage_units` port.** P2b returns the best-estimate SA on death plus vested bonus
   times opening lives (coverage-unit basis 0) so the abstract port is satisfied; P4
   overrides it with `@override` and the switch.
10. **The surplus analysis drops the workbook's last-step mask** (it zeroes the final step
    of its fixed grid). AVK projections extend past every policy's term, where every term
    is nil.
11. **Integer floor codes.** The binding floor is a code (0 n/a, 1 GPV, 2 surrender value,
    3 paid-up value, 4 zero); the surrender-value binding (P2a) and the floor code are
    written as integers in the output and described in the product page.

## Global constraints

- Formula rules as in P2a. `abs` is not a construct: write `max(x, -x)`.
- New formula modules go into the import-linter formula contract and the mypy formula
  override.
- Every existing product's saved results stay byte-identical. New PARTICIPATING saved tables
  need maintainer approval: stop before committing them (Task 9).
- Memory and runtime: one test suite at a time; focused tests while working; the 10k
  generation and `pytest -m slow` once each, in the foreground, nothing else running.
- Keep `docs/superpowers/plans/par-p2b-log.md` current.

## Review focus

1. Reserve: the floored value is what is rolled back; P21 holds every month; the reserve
   never moves with the selected scenario (H1).
2. The par fund identity (P7) holds every month per policy and in aggregate, with the
   estate per policy summing to the portfolio estate.
3. Tax never negative and the loss account reconciles (P29); a loss month books no credit.
4. MCEV: the capital identity (P27) and the direct build (P28) on every policy; frictional
   cost never negative (U4).
5. Kernel-versus-oracle parity for every column below on the parity book.

---

## Column contract

Notation as in P2a; `IF_b` is `in_force_end` on basis b, `v_b` is P2a `discount_factor`.

### Task 1 module: cashflows and liabilities (`cashflows.py`; bases: all)

Bindings: `cf_expense_mult_be = run_param("expense_mult", monthly=True)`,
`prudent_margin_expense`, `prudent_margin_inflation`, `expense_inflation`, the commission
table (P2a).

| Column | Formula (AVK) | Workbook R / BE / MC | Pinned by |
|---|---|---|---|
| `cf_expense_mult` | base (be): `self.cf_expense_mult_be[t]`; `@on("reserving")`: `1 + self.prudent_margin_expense`; `@on("mc")`: `1.0` | multiplier in I, J, K | oracle |
| `cf_inflation` | base (be): `as_inflation(t)`; `@on("reserving")`: `(1 + self.expense_inflation + self.prudent_margin_inflation) ** (t / 12)`; `@on("mc")`: `(1 + self.expense_inflation) ** (t / 12)` | F | oracle |
| `lives_serviced` | `(t > 0) * prev(self.in_force_end, 0)` | E | oracle |
| `premium_income` | `premium_due(t) * self.policy.Instalment * prev(self.active_end, 0)` | G | oracle |
| `commission` | `premium_income(t) * self.commission[policy_year(t)]` | H | oracle |
| `acquisition_expense` | `(t > 0) * (pm == 1) * (self.acquisition_expense_fixed + self.acquisition_expense_pct_ap * self.policy.Annualised_Premium) * cf_expense_mult(t) * cf_inflation(t) * prev(self.active_end, 0)` | I | oracle |
| `maintenance_expense` | `(t > 0) * in_projection(t) * self.maintenance_expense_pa / 12 * cf_expense_mult(t) * cf_inflation(t) * lives_serviced(t)` | J | oracle |
| `claim_expense_outgo` | `self.claim_expense * cf_expense_mult(t) * cf_inflation(t) * (deaths_active(t) + deaths_paid_up(t) + surrenders_active(t) + surrenders_paid_up(t) + maturities_active(t) + maturities_paid_up(t))` | K | oracle (maturities carry claim expense here, not in the asset share) |
| `death_outgo` | `deaths_active(t) * death_benefit(t) + deaths_paid_up(t) * pup_death_payable(t)` | N | oracle |
| `maturity_outgo` | `maturities_active(t) * maturity_benefit(t) + maturities_paid_up(t) * pup_maturity_payable(t)` | O | oracle |
| `surrender_outgo` | `surrenders_active(t) * sv_pp(t) + surrenders_paid_up(t) * pup_sv_payable(t)` | P | oracle (reserving: central path) |
| `bonus_vesting_if` | `rb_vesting(t) * active_end(t)` | Q | oracle |
| `sh_transfer_if` | `rb_vesting(t) * unit_pv(t) * active_end(t) * self.policy.R_shareholder_fraction` | R | oracle |
| `start_net` | `commission(t) + acquisition_expense(t) + maintenance_expense(t) - premium_income(t)` | S | oracle |
| `start_interest` | `start_net(t) * disc_rate(t)` | T | oracle |
| `end_net` | `death_outgo(t) + maturity_outgo(t) + surrender_outgo(t) + claim_expense_outgo(t) + sh_transfer_if(t)` | U | oracle |
| `net_outgo` | `start_net(t) + start_interest(t) + end_net(t)` | V | P19: equals the sum of the three parts |
| `pv_net_from` | `(nxt(self.pv_net_from, 0) + net_outgo(t)) / (1 + disc_rate(t))` | — | — |
| `liability_if` | `nxt(self.pv_net_from, 0)` | X | oracle; on reserving it is the unfloored GPV (Reserve F) |
| `liability_pp` | `if_(in_force_end(t) <= 1e-9, 0, liability_if(t) / max(in_force_end(t), 1e-9))` | Y | oracle |
| `pv_net_disc_from` | `net_outgo(t) * discount_factor(t) + nxt(self.pv_net_disc_from, 0)` | — | — |
| `liability_summed` | `if_(discount_factor(t) == 0, 0, nxt(self.pv_net_disc_from, 0) / max(discount_factor(t), 1e-300))` | Z | P15, P20: equals `liability_if` every month, every basis, money tolerance |
| `benefit_outgo` (port) | `death_outgo(t) + maturity_outgo(t) + surrender_outgo(t)` | — | — |
| `acquisition_cost` (port) | `commission(t) + acquisition_expense(t)` | — | — |
| `expense_outgo` (port) | `maintenance_expense(t)` | — | — |

The benefit-outgo presentation holds the bonuses inside the benefits and is the one the
liability uses (workbook register item 14); `bonus_vesting_if` and `sh_transfer_if` are the
bonus-cost presentation, reported alongside. The workbook's P19 is the start and end of
month split above, and that is the test. No test claims a reconciliation between the two
presentations: the workbook does not hold one (see the PL report).

### Task 2 module: reserve and floors (`reserves.py`; reserving, compiled once)

| Column | Formula (AVK) | Workbook Reserve | Pinned by |
|---|---|---|---|
| `res_in_force` | `at_basis("reserving", self.in_force_end)(t)` | C | — |
| `res_rate` | `at_basis("reserving", self.disc_rate)(t)` | D | — |
| `res_net_outgo` | `at_basis("reserving", self.net_outgo)(t)` | E | — |
| `res_unfloored_if` | `at_basis("reserving", self.liability_if)(t)` | F | oracle |
| `res_roll` | `(res_held_if(t) + res_net_outgo(t)) / (1 + res_rate(t))` | — | — |
| `res_raw_if` | `nxt(self.res_roll, 0)` | G | oracle |
| `res_raw_pp` | `if_(res_in_force(t) <= 1e-9, 0, res_raw_if(t) / max(res_in_force(t), 1e-9))` | H | oracle |
| `res_closed` | `pm > term_months(t) or maturity(t)` | condition in J, L, M | — |
| `res_floor_sv` | `if_(res_closed(t), 0, at_basis("reserving", self.sv_pp)(t))` | J | oracle |
| `res_floor_paid_up` | `if_(paid_up_status(t), ssv_comparator(t), 0)` | K | oracle |
| `reserve_pp` | `if_(res_closed(t), 0, max(res_raw_pp(t), 0, res_floor_sv(t), res_floor_paid_up(t)))` | L | oracle; P4 |
| `reserve_floor_code` | `if_(res_closed(t), 0, if_(reserve_pp(t) <= res_raw_pp(t) + 0.005, 1, if_(max(reserve_pp(t) - res_floor_sv(t), res_floor_sv(t) - reserve_pp(t)) < 0.005, 2, if_(max(reserve_pp(t) - res_floor_paid_up(t), res_floor_paid_up(t) - reserve_pp(t)) < 0.005, 3, 4))))` | M | oracle (code), D3 |
| `res_held_if` | `reserve_pp(t) * res_in_force(t)` | N | oracle |
| `res_floor_adjustment` | `res_held_if(t) - res_raw_if(t)` | O | oracle |
| `res_rolled_forward` | `res_held_if(t) * (1 + nxt(self.res_rate, 0)) - nxt(self.res_net_outgo, 0)` | P | oracle |
| `res_roll_overshoot` | `res_rolled_forward(t) - nxt(self.res_held_if, 0)` | Q | P21: equals `res_floor_adjustment(t) x (1 + res_rate(t + 1))` |
| `sar_raw_pp` | `sa_on_death(t) + at_basis("reserving", self.rb_vested)(t) - reserve_pp(t)` | S | oracle; D2 |
| `sar_pp` | `max(0, sar_raw_pp(t))` | T | P14 |

### Task 3 module: par fund, estate, surplus (`par_fund.py`; best estimate with the reserving reserve, compiled once)

Bindings: `opening_estate_flat`, `opening_estate_pct`, `estate_absorbs`, `tax_rate`.

| Column | Formula (AVK) | Workbook ParFund | Pinned by |
|---|---|---|---|
| `pf_return` | `at_basis("be", self.fund_return)(t)` | C | — |
| `pf_in_force` | `at_basis("be", self.in_force_end)(t)` | D | — |
| `asset_shares_if` | `at_basis("be", self.as_close)(t) * pf_in_force(t)` | E | oracle |
| `guarantee_cost_maturity_pp` | `at_basis("be", self.as_q_maturity)(t) * maturity(t) * max(0, at_basis("be", self.as_guarantee)(t) - at_basis("be", self.as_claim)(t))` | — (decision 6) | hand case |
| `estate_absorbed_pp` | `at_basis("be", self.as_estate_absorbs)(t) - (1 - self.estate_absorbs) * guarantee_cost_maturity_pp(t)` | BA | oracle (switch 1) |
| `shareholder_guarantee_cost` | `(1 - self.estate_absorbs) * guarantee_cost_maturity_pp(t) * prev(self.pf_in_force, 0)` | — | hand case |
| `estate` | `if_(t == 0, self.opening_estate_flat + self.opening_estate_pct * res_held_if(t), (prev(self.estate, 0) - prev(self.pf_in_force, 0) * estate_absorbed_pp(t)) * (1 + pf_return(t) * (1 - self.tax_rate)))` | G | oracle; P9 reported |
| `fund_assets` | `if_(t == 0, asset_shares_if(t) + estate(t), (prev(self.fund_assets, 0) + prev(self.pf_in_force, 0) * (as_premium - as_commission - as_acquisition - as_maintenance - as_claim_expense - as_death_paid - as_surrender_paid - as_sh_transfer - as_cost_of_capital - as_maturity_payment) + shareholder_guarantee_cost(t)) * (1 + pf_return(t) * (1 - self.tax_rate)))`, every `as_*` read `at_basis("be", ...)(t)` in that order | F | oracle; P7 |
| `fund_identity` | `fund_assets(t) - asset_shares_if(t) - estate(t)` | H | P7: nil within the money tolerance |
| `res_open_held` | `prev(self.reserve_pp, 0) * prev(self.pf_in_force, 0)` | J | oracle |
| `res_interest` | `res_open_held(t) * pf_return(t)` | K | oracle |
| `net_outgo_be` | `at_basis("be", self.net_outgo)(t)` | L | — |
| `res_close_held` | `reserve_pp(t) * pf_in_force(t)` | M | oracle |
| `surplus_arising` | `(t > 0) * (res_open_held(t) + res_interest(t) - net_outgo_be(t) - res_close_held(t))` | N | oracle |
| `population_scale` | `if_(prev(self.res_in_force, 0) <= 0, 0, prev(self.pf_in_force, 0) / max(prev(self.res_in_force, 0), 1e-300))` | O | oracle |
| `surplus_mortality` | `(t > 0) * (reserve_pp(t) * ((d_a_be + d_p_be) - (d_a_r + d_p_r) * population_scale(t)) - (death_outgo_be - death_outgo_r * population_scale(t)))` | P | oracle |
| `surplus_surrender` | as mortality on `surrenders_active + surrenders_paid_up + lapses_nv` and `surrender_outgo` | Q | oracle |
| `surplus_maturity` | as mortality on `maturities_active + maturities_paid_up` and `maturity_outgo` | R | oracle |
| `surplus_expense` | `(t > 0) * ((mnt_r + acq_r + clm_r + com_r - prem_r) * population_scale(t) - mnt_be - acq_be - clm_be - com_be + prem_be)` | S | oracle |
| `surplus_investment` | `(t > 0) * (pf_return(t) - res_rate(t)) * res_open_held(t)` | T | oracle |
| `surplus_transfer` | `(t > 0) * (sh_transfer_if_r * population_scale(t) - sh_transfer_if_be)` | U | oracle |
| `surplus_flooring` | `(t > 0) * (prev(self.reserve_pp, 0) - prev(self.res_raw_pp, 0)) * prev(self.pf_in_force, 0) * (1 + res_rate(t))` | V | oracle |
| `surplus_residual` | `surplus_arising(t) - surplus_mortality(t) - surplus_expense(t) - surplus_surrender(t) - surplus_maturity(t) - surplus_investment(t) - surplus_transfer(t) - surplus_flooring(t)` | W | P8 |
| `ph_distribution` | `at_basis("be", self.as_bonus_cost)(t) * prev(self.pf_in_force, 0)` | X | oracle |
| `sh_transfer_fund` | `ph_distribution(t) * self.policy.R_shareholder_fraction` | Y | P6: equals distribution / 9 |
| `fund_cost_total` | `ph_distribution(t) / self.policy.R_policyholder_share` | Z | oracle |
| `estate_ratio` | `if_(res_close_held(t) <= 0, 0, estate(t) / max(res_close_held(t), 1e-300))` | AB | oracle |

`d_a_be` stands for `at_basis("be", self.deaths_active)(t)`, `_r` for the reserving basis;
write each read in full. Keep the workbook's order of terms (above) inside each
expression.

### Task 4 module: capital, profit, tax (`capital.py`; compiled once)

Bindings: `contingency_rate`, `hurdle_rate`, `tax_rate`.

| Column | Formula (AVK) | Workbook Solvency | Pinned by |
|---|---|---|---|
| `rsm_reserve_part_pp` | `self.policy.R_rsm_reserve_factor * reserve_pp(t)` | H | oracle |
| `rsm_sar_part_pp` | `self.policy.R_rsm_sar_factor * sar_pp(t)` | I | oracle |
| `rsm_pp` | `rsm_reserve_part_pp(t) + rsm_sar_part_pp(t)` | J | oracle |
| `rsm_if` | `rsm_pp(t) * pf_in_force(t)` | K | oracle |
| `capital_pp` | `rsm_pp(t) * self.policy.R_control_level` | L | oracle |
| `capital_if` | `capital_pp(t) * pf_in_force(t)` | M | oracle |
| `capital_proxy_gap` | `at_basis("be", self.as_capital_proxy)(t) - capital_pp(t)` | N | oracle |
| `profit_transfer` | `at_basis("be", self.sh_transfer_if)(t)` | O | oracle |
| `capital_interest` | `(t > 0) * prev(self.capital_if, 0) * pf_return(t)` | P | oracle |
| `profit_before_tax` | `profit_transfer(t) + capital_interest(t) - shareholder_guarantee_cost(t)` | Q | oracle (switch 1) |
| `tax_loss_bf` | `prev(self.tax_loss_cf, 0)` | R | oracle |
| `tax_relief_used` | `min(max(profit_before_tax(t), 0), tax_loss_bf(t))` | S | oracle |
| `taxable_profit` | `max(0, profit_before_tax(t) - tax_relief_used(t))` | T | oracle |
| `tax_loss_cf` | `tax_loss_bf(t) - tax_relief_used(t) + max(0, -profit_before_tax(t))` | U | P29 |
| `shareholder_tax` | `taxable_profit(t) * self.tax_rate` | V | P29: never negative |
| `profit_after_tax` | `profit_before_tax(t) - shareholder_tax(t)` | Y | oracle |
| `contingency_appropriation` | `max(0, profit_after_tax(t)) * self.contingency_rate` | Z | oracle |
| `profit_after_appropriation` | `profit_after_tax(t) - contingency_appropriation(t)` | AA | oracle |
| `capital_increase` | `(t > 0) * (capital_if(t) - prev(self.capital_if, 0))` | AB | oracle |
| `distributable_profit` | `profit_after_appropriation(t) - capital_increase(t)` | AC | oracle |
| `distributable_discounted` | `distributable_profit(t) * (1 + self.hurdle_rate) ** (-t / 12)` | AD | oracle |
| `vif_trad_from` | `distributable_discounted(t) + nxt(self.vif_trad_from, 0)` | — | — |
| `vif_traditional` | `nxt(self.vif_trad_from, 0) * (1 + self.hurdle_rate) ** (t / 12)` | below-grid sum (step 0) | oracle at step 0 |

The workbook's profit is the shareholder transfer plus interest on capital held (design
5.14). Capital at step 0 is held (the workbook's capital is not nil at the valuation
instant, unlike UL's).

### Task 5 module: MCEV (`mcev.py`; mc, compiled once)

Bindings: `ra_coc_rate`, `par_investment_expense`, `nh_capital_flat`, `nh_capital_ratio`,
`tax_rate`.

| Column | Formula (AVK) | Workbook MCEV | Pinned by |
|---|---|---|---|
| `mc_in_force` | `at_basis("mc", self.in_force_end)(t)` | B | — |
| `mc_v` | `at_basis("mc", self.discount_factor)(t)` | C | — |
| `mc_rate` | `at_basis("mc", self.disc_rate)(t)` | E of YieldCurves | — |
| `mc_guarantee_cost` | `(1 - self.estate_absorbs) * maturity(t) * as_q_maturity(t) * max(0, at_basis("mc", self.as_guarantee)(t) - at_basis("mc", self.as_claim)(t)) * prev(self.mc_in_force, 0)` | — (decision 6) | hand case |
| `mcev_transfer` | `at_basis("mc", self.sh_transfer_if)(t) - mc_guarantee_cost(t)` | D | oracle (switch 1) |
| `mcev_transfer_tax` | `mcev_transfer(t) * self.tax_rate` | E | oracle |
| `mcev_transfer_after_tax` | `mcev_transfer(t) - mcev_transfer_tax(t)` | F | oracle |
| `pvfp_flow` | `mcev_transfer_after_tax(t) * mc_v(t)` | G | oracle |
| `mcev_capital` | `capital_if(t)` | H | oracle |
| `capital_movement` | `(t > 0) * (mcev_capital(t) - prev(self.mcev_capital, 0))` | I | oracle |
| `capital_movement_disc` | `capital_movement(t) * mc_v(t)` | J | oracle |
| `capital_rf_return` | `(t > 0) * prev(self.mcev_capital, 0) * mc_rate(t)` | K | oracle |
| `capital_rf_return_disc` | `capital_rf_return(t) * mc_v(t)` | inside the identity | — |
| `capital_rf_tax` | `capital_rf_return(t) * self.tax_rate` | L | oracle |
| `capital_expense` | `(t > 0) * prev(self.mcev_capital, 0) * ((1 + self.par_investment_expense) ** (1 / 12) - 1)` | M | oracle |
| `frictional_flow` | `capital_rf_tax(t) + capital_expense(t)` | N | oracle |
| `frictional_disc` | `frictional_flow(t) * mc_v(t)` | O | oracle |
| `nh_driver` | `(reserve_pp(t) + sar_pp(t)) * mc_in_force(t)` | P | oracle |
| `nh_driver_t1` | `if_(t == 0, nxt(self.nh_driver, 0), prev(self.nh_driver_t1, 0))` | the step-1 driver | — |
| `nh_capital_t1` | `self.nh_capital_flat + self.nh_capital_ratio * nh_driver_t1(t)` | the imported requirement | — |
| `nh_requirement` | `if_(nh_driver_t1(t) <= 0, 0, nh_capital_t1(t) * nh_driver(t) / max(nh_driver_t1(t), 1e-300))` | Q | oracle; equals `nh_capital_t1` at step 1 |
| `crnhr_flow` | `(t > 0) * prev(self.nh_requirement, 0) * self.ra_coc_rate / 12` | R | oracle |
| `crnhr_disc` | `crnhr_flow(t) * mc_v(t)` | S | oracle |
| `direct_flow` | `mcev_transfer_after_tax(t) + capital_rf_return(t) - frictional_flow(t) - capital_movement(t)` | T | oracle |
| `direct_disc` | `direct_flow(t) * mc_v(t)` | U | oracle |
| `pvfp` | from `pvfp_flow` by decision 4 | below-grid PVFP | oracle at step 0 |
| `frictional_cost` | from `frictional_disc` | frictional cost | oracle; U4 |
| `crnhr` | from `crnhr_disc` | CRNHR | oracle |
| `pv_capital_movements` | from `capital_movement_disc` | identity term | P27 |
| `pv_capital_rf_return` | from `capital_rf_return_disc` | identity term | P27 |
| `direct_value` | from `direct_disc` | direct build | P28 |
| `vif_before_tvog` | `pvfp(t) - frictional_cost(t) - crnhr(t)` | VIF + TVOG | oracle (workbook VIF plus its TVOG) |
| `anw` | `mcev_capital(t)` | adjusted net worth | oracle at step 0 |
| `mcev_before_tvog` | `anw(t) + vif_before_tvog(t)` | MCEV + TVOG | oracle |
| `vnb_before_tvog` | `if_(self.policy.Duration_in_Months > 0, 0, vif_before_tvog(t) - reserve_pp(t))` | value of new business (step 0) | hand case (new business only; blank otherwise in the output) |

P27 (test, per policy, at step 0): `anw + pv_capital_movements - pv_capital_rf_return -
capital at the last step x v(last)` is nil (money tolerance). P28: `direct_value` equals
`anw + pvfp - frictional_cost - capital at the last step x v(last)`.

### Task 6 module: outputs (`output_columns.py`, factory)

Follow `src/avk/products/unit_linked/output_columns.py`. Aggregate layers `_reserving`,
`_BE`, `_MC`:

- On every layer: lives (active, paid-up, in force, begin and end), every exit and the
  conversions, the vested bonus stock, the paid-up stocks, the cashflow columns of Task 1,
  `liability_if`, `liability_summed`, the asset share in force (closing x lives) and the
  bonus cost columns.
- Reserving only: `res_held_if`, `res_raw_if`, `res_unfloored_if`, `res_floor_adjustment`,
  sum at risk in force.
- BE only (fund level): `fund_assets`, `estate`, `asset_shares_if`, `surplus_*`,
  `ph_distribution`, `sh_transfer_fund`, `fund_cost_total`, the capital and profit chain of
  Task 4, `shareholder_guarantee_cost`.
- MC only: the MCEV flows and present values of Task 5.

Seriatim at step 0 (design 5.17): reserve, raw GPV, binding floor code, surrender value,
asset share, BEL (be `liability_pp`), MC liability (mc `liability_pp`), required margin,
capital held, traditional VIF, PVFP, frictional cost, CRNHR, `vif_before_tvog`,
`mcev_before_tvog`, sum at risk, AP, SA, the SSV crossover step, the vested bonus. P3 adds
the payout ratio, cost of guarantee and cost of smoothing; P4 the IFRS 17 figures.

Book ratios through `aggregate_ratios` (held amounts over lives, as UL). Regenerate
`docs/reference` with `scripts/generate_reference.py`.

---

### Task 1: Cashflows and liabilities

**Files:** `cashflows.py`, `formulas.py`; tests `tests/participating/test_cashflows.py`.

- [ ] Tests on the P2a one-policy cases and the parity book:
  - P19: `net_outgo == start_net + start_interest + end_net` (bit-identical by
    construction; assert the column is wired, not recomputed).
  - P15, P20: `liability_summed == liability_if` every month on every basis (money
    tolerance); and at step 0 against an independent numpy sum with `(1 + i)^(-t/12)` for
    the flat reserving and be rates and the mc discount factors.
  - Each cashflow on a hand case at one due month and one maturity month.
  - mc ignores the expense stress (`expense_mult` 1.1 moves be and not mc).
  - The surrender benefit on reserving reads the central-path surrender value.
- [ ] Implement. Commit; log.

### Task 2: Reserve and floors

**Files:** `reserves.py`; tests `tests/participating/test_reserve.py`.

- [ ] Tests:
  - P4: `reserve_pp >= res_floor_sv - 0.005` and `>= 0` at every month before maturity.
  - P21: `res_roll_overshoot(t) == res_floor_adjustment(t) x (1 + res_rate(t + 1))` (money
    tolerance) every month; U2: the reserve roll-forward ties.
  - Without binding floors (a case where the GPV exceeds every floor) the held reserve
    equals the unfloored liability every month.
  - A case where the surrender-value floor binds early and the GPV later; the floor code
    sequence.
  - A paid-up record whose paid-up value floor binds (code 3).
  - H1: a different `par_fund_return` path leaves every reserve column bit-identical.
  - H9: lowering the valuation rate by 1 pp reduces the number of months on the
    surrender-value floor (or leaves it), and raises the raw GPV.
  - P14: `sar_pp >= 0` and includes the vested bonus, excludes terminal bonus.
  - P5 (product check, reported): the count of months with `reserve_pp <
    be liability_pp - 0.005` is an output of the test and is written to the log; the test
    asserts the count is computed, not that it is nil.
- [ ] Implement. Commit; log.

### Task 3: Par fund, estate, surplus

**Files:** `par_fund.py`; tests `tests/participating/test_par_fund.py`.

- [ ] Tests:
  - P7 per policy and in aggregate, every month.
  - P6: `sh_transfer_fund == ph_distribution / 9` (1e-12 relative).
  - P8: `sum |surplus_residual| < 0.02 x max(1, sum |surplus_arising|)` per policy (the
    workbook's threshold) and in aggregate; log the largest ratio.
  - P9 (product check): the aggregate estate's minimum is reported; the test fails only
    if the aggregate estate is negative on the public demo (the demo basis is calibrated
    so that it is not).
  - Opening estate: `flat + pct x reserve(0)`; the portfolio estate is the sum of the
    per-policy estates.
  - `estate_absorbs = 0` on a case with a biting maturity guarantee: the estate deducts less
    by exactly the guarantee cost, fund assets rise by it, P7 holds, profit before tax
    falls by it; with 1 every column is bit-identical to the default.
  - H7: raising the declared rate by 2 pp raises the reserve and lowers the estate.
- [ ] Implement. Commit; log.

### Task 4: Capital, profit, tax

**Files:** `capital.py`; tests `tests/participating/test_capital_profit.py`.

- [ ] Tests:
  - P29: `shareholder_tax >= 0` every month; `tax_loss_cf == tax_loss_bf - relief +
    max(0, -pbt)`; a hand case with a loss in month 1 relieved in months 2 and 3 books no
    tax credit.
  - Capital held equals `control level x (f1 x reserve + f2 x floored SAR) x lives`.
  - The contingency appropriation is nil in a loss month.
  - `vif_traditional` at step 0 equals the numpy sum of discounted distributable profit.
- [ ] Implement. Commit; log.

### Task 5: MCEV

**Files:** `mcev.py`; tests `tests/participating/test_mcev.py`.

- [ ] Tests (every policy of the parity book):
  - P27 capital identity at step 0 (money tolerance).
  - P28 direct build equals the component build.
  - U4 `frictional_cost >= -0.005` at step 0.
  - `nh_requirement(1) == nh_capital_t1`, and the run-off follows the driver.
  - With `nh_capital_ratio = r` and flat 0, `nh_requirement(t) = r x nh_driver(t)`.
  - `vnb_before_tvog` only for new business.
- [ ] Implement. Commit; log.

### Task 6: Outputs and reference

**Files:** `output_columns.py`, `factory.py` (output schema, aggregate ratios),
`docs/reference/*` (generated); tests `tests/participating/test_outputs.py`.

- [ ] Tests: the schema builds without duplicate names; every source column exists in the
  kernel manifest on its stated basis; seriatim step-0 rows for the demo book have the
  listed columns; aggregate per-policy ratios are held amounts over lives.
- [ ] Implement; regenerate the reference pages (`uv run python
  scripts/generate_reference.py`, then `--check`). Commit; log.

### Task 7: Oracle parity

**Files:** `tests/participating/parity_map.py` (extend), `tests/participating/test_kernel_parity_p2b.py`.

The oracle API is as in the P2a plan, Task 7 (`oracle.project(policy, basis, options)`,
`Result.monthly[sheet][column]`, the adapter `oracle_policy`, `oracle_basis`,
`oracle_options`). This plan's sheets: `cashflows_reserving`, `cashflows_be`,
`cashflows_mc` (one sheet per basis, unprefixed columns), `reserve`, `par_fund`,
`solvency`, `mcev`.

**Live formulas are the reference, never the workbook's stored results.** The PO log found
that the stored BookResults values of TVOG, VIF, CRNHR and the risk adjustment disagree with
the workbook's own live formulas (the stored VIF deducts TVOG twice). The oracle computes the
live values; compare with `Result.book` and `Result.mcev`, never with a stored table.

- [ ] Map every column of this plan in `MAP` (or list it with a reason). Examples:
  `(liability_if, "be") -> ("cashflows_be", "liability", "value")`,
  `(start_interest, "mc") -> ("cashflows_mc", "start_interest", "value")`,
  `(res_raw_pp, None) -> ("reserve", "raw_reserve", "value")`,
  `(reserve_floor_code, None) -> ("reserve", "binding", "identifier")`,
  `(estate, None) -> ("par_fund", "estate", "value")`,
  `(surplus_mortality, None) -> ("par_fund", "mortality_surplus", "value")`,
  `(loss_carried_forward, None) -> ("solvency", "loss_carried_forward", "value")`,
  `(frictional_flow, None) -> ("mcev", "friction", "value")`. Where the oracle's floor
  code differs in encoding, map through a fixed dictionary in `parity_map.py`.
- [ ] Run the parity book with `oracle_options` on the central path, on
  `oracle.scenario_options(basis, months, 3, options)` (equity down) and with
  `RunOptions(stress=7)` against the kernel's `equity_fall` equal to the basis's equity
  stress size. Compare every mapped column, every basis, every oracle month with
  `parity_check`, never relaxing. Record the maxima in the log.
- [ ] **CRNHR in ratio form.** The oracle's non-hedgeable requirement at step 1 is the
  policy's stress-based figure (`Result.risk_capital["nonhedgeable"]`); the kernel's is
  `nh_capital_flat + nh_capital_ratio x driver(1)` (decision 7). The CRNHR and the
  requirement run-off are linear in it, so compare `nh_requirement / nh_capital_t1` with
  `monthly["mcev"]["nonhedgeable_requirement"] / risk_capital["nonhedgeable"]` per month,
  and `crnhr / nh_capital_t1` with `Result.mcev["crnhr"] / risk_capital["nonhedgeable"]`
  (value class; skip a policy whose oracle requirement is nil and say so). Columns that
  depend on the CRNHR (`vif_before_tvog`, `mcev_before_tvog`) are compared as
  `vif_before_tvog - crnhr` with `mcev["vif"] + mcev["tvog"] - mcev["crnhr"]`. A one-policy
  run with `nh_capital_flat` set to the oracle's figure and ratio 0 checks the direct form
  on three policies.
- [ ] **VIF before TVOG.** The oracle's live `mcev["vif"]` deducts TVOG once
  (`pvfp - friction - crnhr - tvog`); compare `vif_before_tvog` with `mcev["vif"] +
  mcev["tvog"]` (subject to the CRNHR form above). The workbook's stored VIF, which deducts
  TVOG twice, is not a reference; the product page says so.
- [ ] **`estate_absorbs`.** The PO log confirms that the workbook's estate switch has no
  live formula dependency (the oracle's `estate_on` changes nothing). Parity runs use
  `estate_absorbs = 1` only; the value 0 is pinned by the hand cases of Tasks 3 and 5
  (decision 6).
- [ ] The step-0 headline figures per policy against `Result.book` (`reserve`,
  `raw_reserve`, `surrender`, `asset_share`, `liability_be`, `liability_mc`,
  `solvency_margin`, `capital_held`, `traditional_vif`, `pvfp`, `friction`) and
  `Result.mcev` (`pvfp`, `friction`, the capital identity terms; `crnhr`, `vif`, `value`
  as above).

### Task 8: Invariance and the JIT guard

- [ ] Batch and thread invariance of every output on the parity book (sizes 1, 7, 40;
  threads 1 and 4), bit-identical.
- [ ] `NUMBA_DISABLE_JIT=1` on `test_reserve.py` and `test_mcev.py`.
- [ ] Record compile time and the 1,000-policy run time.

### Task 9: Demo saved results at 10k

**Files:** `src/avk/testing/demo.py` (`PRODUCT_MODES["PARTICIPATING"] = ("valuation",)`),
`tests/regression/test_demo_suite.py`, `tests/saved/demo/10000/PARTICIPATING/valuation/*`,
`tests/saved/demo/MANIFEST.json`.

- [ ] Generate only PARTICIPATING valuation at 10,000 (`uv run python -m avk.testing.demo
  --product PARTICIPATING --modes valuation` or the module's documented entry). Compare the
  manifest with git: only new PARTICIPATING entries; every existing hash unchanged.
- [ ] Add the mode to `test_public_10k`.
- [ ] Write the saved-results explanation in the log: files, rows and columns; at step 0
  the totals of reserve, raw GPV, SV, AS, BEL, MC liability, capital, estate, PVFP, VIF and
  MCEV before TVOG; the floor code counts; the aggregate estate path's minimum; P5 and P8
  results; why each sign is what it is (for example the negative BEL of profitable
  business).
- [ ] **Stop before committing the saved tables. The orchestrator obtains maintainer
  approval.** Commit the code; log.

### Task 10: Documentation and checks

**Files:** `docs/products/participating.md` (valuation: cashflows and timing, the three
bases, reserve and floors, the estate and its per-policy convention, analysis of surplus,
capital and its unverified factors, profit, tax with loss carry-forward, MCEV and its
identities, the CRNHR capital convention, outputs, checks and which are product checks),
`CHANGELOG.md`.

- [ ] Every CLAUDE.md check (except `uv sync`) and `uv run pytest -m slow` (projection
  changed). Paste the summaries into the log.
- [ ] Final report in the log: tasks, test counts, parity maxima, saved-results summary,
  decisions, open points for P3 and P4.

## Checks of design section 6 owned here

P4, P5 (reported), P6 (fund level), P7, P8, P9 (reported), P14, P15, P19, P20, P21, P27,
P28, P29, U2, U4; U1 is P2a's; U3 and U5 are P1's (input and demo generator; if P1 lacks
them, add them in Task 1 and note it). P10 to P13, P22 to P26 and P11 are P3's and P4's.

## Done when

Every task's tests pass; every CLAUDE.md check and the slow suite pass; every column agrees
with the oracle; every existing saved table is byte-identical; the PARTICIPATING valuation
tables at 10k are generated and await approval; `par-p2b-log.md` holds the explanation.

## Questions for the maintainer (default the orchestrator takes)

1. Approve the new PARTICIPATING valuation saved tables at 10k.
2. CRNHR capital: the workbook imports one non-hedgeable requirement and runs it off on each
   policy's driver. Default: `flat + ratio x driver(1)` from product parameters now; a
   two-stage option (StressCapital's per-policy requirement fed to the valuation) in P5.
3. `estate_absorbs = 0`: the workbook does not wire the switch. Default: decision 6 (the
   guarantee part of the maturity cost moves to the shareholder, as a profit charge and a
   capital injection into the fund).
4. The workbook's annual analysis (Analysis sheet): design 5.17 says the existing calendar or
   policy-year output keys do it, but the run layer has no annual aggregation today.
   Default: defer to P5; the monthly aggregate carries every figure.
5. CRNHR is charged at the IFRS 17 cost-of-capital rate (workbook), not the hurdle rate.
   Default: keep (one parameter, `ra_coc_rate`).
