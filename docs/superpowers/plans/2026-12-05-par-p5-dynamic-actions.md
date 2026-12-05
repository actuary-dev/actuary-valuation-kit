# PAR P5: dynamic bonus rule and dynamic lapses — implementation plan

> **For agentic workers:** implement this plan task by task, test first, inline (no
> sub-agents). Steps use checkbox (`- [ ]`) syntax. Codex: leave changes uncommitted.

**Goal:** Design amendment 9. Two optional features of PARTICIPATING, both off by default:

- **Dynamic bonus rule (management action).** At each projected policy anniversary on the
  best-estimate basis, the reversionary rate declared is set by an explicit, bounded rule
  from the path's state before the declaration.
- **Dynamic lapses (policyholder behaviour).** On the same basis, a bounded multiplier on
  the discontinuance rate and the paid-up surrender rate responds to the cut in the
  declared rate below the policy's base rate.

Switched off, every PARTICIPATING column on every basis is bit-identical to the P4 merge,
oracle parity with the workbook is unchanged, and every saved table is byte-identical.
Switched on, the bonus cost, the one-ninth transfer, the asset share, surrender values,
liabilities, estate, supportability, TVOG, IFRS 17 and stress capital follow through the
existing formulas.

**Prerequisites:** P4 merged into `feature/participating`. Cut `par/p5-dynamic-actions`.
Read `par-p2a-log.md`, `par-p2b-log.md`, `par-p3-log.md`, `par-p4-log.md` (names as built;
the assumed names below map onto them), this plan's log
[`par-p5-plan-log.md`](par-p5-plan-log.md), `src/avk/products/participating/` and
`tests/participating/oracle.py`.

**Spec:** design section 11, amendment 9, and sections 2 (anti-goals), 5.6 to 5.9, 5.13
to 5.16. The workbook has neither feature: the reference is the extended oracle plus hand
cases. The private source material is not needed and must not be read into the repository.

## Decisions (made here; record any deviation in the log)

1. **Switches are data.** The rule and its switch live in `par_bonus_rates` (one row per
   variant, `B_` policy fields), beside `bonus_mode`: bonus management is set per variant.
   The lapse switch also lives there, because its driver is that variant's rule and a
   per-row validation can require the rule (decision 6). The lapse response parameters are
   experience assumptions and live in `product_parameters` (column `PARTICIPATING`),
   beside `paid_up_surrender_rate`, so sensitivities and stresses can move them. Every new
   field is required (no hidden defaults); the demo basis carries realistic invented
   values with both switches 0. Every new term is gated by `if_` on the switch, and the
   neutral arm is the existing expression, so the gated-off arithmetic yields the old bits.
   A product-class extension (`definition(extensions)`) was rejected: the run layer never
   passes extensions, and a per-variant data switch matches `bonus_mode`, `ssv_basis` and
   the UL P6 practice.

2. **The features act on `be` only; `reserving` and `mc` are static by construction.**
   The reserving basis keeps its prescribed valuation rate and static lapses with margins
   (brief). The `mc` basis is one deterministic certainty-equivalent path, and its base
   rate is calibrated to be supportable on that path (P3); a rule measured against the
   basis's own reference return is identically inactive there, and a rule measured
   against the central expected return would cut `mc` bonuses systematically and count
   the lower `mc` rate twice. Management actions and behaviour therefore reach the market
   consistent value through TVOG, the eight `be` paths, as the workbook's MCEV deducts
   TVOG. The gating is structural: `@on("reserving")` and `@on("mc")` overrides return the
   static rate and a lapse multiplier of 1, so those bases carry no rule dependency in the
   compiled graph. **This narrows the brief's "be and mc"; it is question 1.**

3. **Cross-basis reads never see dynamic values.** Today the reserving and `mc` columns
   read several `be` columns (design call 8 and the asset-share ladder). With a switch on,
   those `be` values move with the selected scenario, so the reserve and the `mc` values
   would too. Each such read is redirected to a static source that equals today's value
   bit for bit when the switches are off:
   - **Static decrements are the `mc` decrements.** By design 5.7 `mc` reads the
     best-estimate decrements; the `mc` columns use the same formulas, bindings and
     stresses as `be`, and with decision 2 they never carry the multiplier. With the
     switches off, `mc` and `be` decrement columns are equal bit for bit (Task 3 proves
     it on every P4 stress), so reading `at_basis("mc", x)` where today's code reads
     `at_basis("be", x)` changes no bit.
   - **Static bonus is a small shadow chain on `be`** (`*_static`, 9 columns: the existing
     formulas with the base rate), because `mc` has its own rate.
   - The redirected reads: the asset-share decrement sources on `reserving` and `mc`; the
     `be` bonus amounts read by the reserving (central-path) ladder; the `be` vested bonus
     in the GSV and the paid-up comparator on `reserving` and `mc`; the `be` vested bonus
     carried into `mc` paid-up policies. The `be` basis reads its own dynamic values.

4. **The declaration cost is valued on expected decrements.** `unit_pv` (the present value
   of a unit of guarantee) is a backward recursion over future exits that the asset share
   reads forward. If future exits depended on future rates, and rates on the asset share,
   the compiled graph would contain a forward-backward cycle whatever the switch value.
   `unit_pv` on `be` therefore reads the static (`mc`) decrements. Management values a
   declaration with its expected decrements, not with the path's future behaviour, so this
   is also the right economics. Off, the values are bit-identical (decision 3).

5. **The bonus rule** (be, policy with `B_dynamic_bonus = 1`, at a projected anniversary
   `t`, that is `bonus_vests(t) = 1`):

   ```
   e(t)     = (AS(t-1) - Y(t-1)) / (SA + RB_open(t))          investment experience
   r*(t)    = r0 + lambda * e(t)                                target rate
   D(t)     = q * floor( clip(r*(t) - r_prev(t), -d_cut, d_rise) / q + 1/2 )
   r(t)     = clip(r_prev(t) + D(t), r_min, r_max)              declared rate
   r_prev(t)= rate held at t-1 (r0 at the valuation date)
   ```

   - `AS` is the closing asset share per policy in force on the path (`as_close`).
   - `Y` is the same monthly cash movements accumulated at the reference return instead
     of the path's: `Y(0) = AS(0)`; `YB(t) = Y(t-1) + (as_before_return(t) - as_open(t))`;
     `Y(t) = YB + YB*c - tau*(YB*c)` (the ladder's operation order), nil at maturity and
     outside the term; `c = (1 + net_fund_return_annual)^(1/12) - 1`, the central monthly
     return without the equity loss; `tau` the asset-share tax rate. `AS - Y` is what the
     path's investment experience added to or took from the asset share since the
     valuation date; dividing by the guaranteed benefit before the declaration
     (`SA + RB_open`, never below SA, so no guard is needed) gives the deficit or surplus
     as a share of the guarantee it must support.
   - `r0` is the policy's current declared rate on the basis (`rb_rate_basis`: `rate_be`,
     or `rate_be_derived` in bonus mode 1). The target moves the rate back to `r0` when
     experience recovers (no ratchet).
   - Parameters (`par_bonus_rates`): `lambda` = `rule_sensitivity`, `d_cut` =
     `rule_max_cut`, `d_rise` = `rule_max_rise`, `r_min` = `rule_rate_floor` (at least 0),
     `r_max` = `rule_rate_cap`, `q` = `rule_rate_step` (the declared-rate granularity,
     positive).
   - Between anniversaries the held rate is unchanged; the interim bonus uses the held
     rate (the last declaration), and the anniversary month uses the new one.
   - It reads only `prev` values and `rb_open`: no circularity, no iteration in the kernel.
   - **Central path inert.** On the central path `AS` and `Y` differ only by rounding, so
     `|lambda*e| < q/2` and `D = 0` exactly: every column is bit-identical to the rule off.
     The quantisation also mirrors practice (rates are declared in round steps). The
     equity stress moves `AS` but not `Y`, so the rule responds to it; mortality, lapse
     and expense stresses move both alike, so it does not (investment-driven action).
   - Candidates rejected (log): `AS / (SA + RB)` against a fixed target drifts with
     duration (about 0.4 mid-term, above 1 at maturity) and misfires; `AS` against the
     reserving-basis (central) asset share is neutralised by every P4 stress, which the
     central ladder shares; a trailing fund-return rule ignores the accumulated buffer.

6. **Dynamic lapses** (be, policy with `B_dynamic_lapses = 1`, which requires
   `B_dynamic_bonus = 1`):

   ```
   u(t) = r0 - r_held(t-1)                                       cut below the base rate
   m(t) = clip(1 + b_cut*max(0, u) - b_rise*max(0, -u), m_min, m_max)
   lapse_annual(t)          = table * lapse_factor(t) * m(t)
   pup_surrender_monthly(t) = 1 - (1 - min(pup_rate * lapse_factor(t) * m(t), 0.99))^(1/12)
   ```

   Product parameters: `dyn_lapse_cut_slope` (`b_cut`), `dyn_lapse_rise_slope` (`b_rise`),
   `dyn_lapse_mult_floor` (`m_min`, positive, at most 1), `dyn_lapse_mult_cap` (`m_max`,
   at least 1). `m` multiplies the stress or margin factor, before the 0.99 caps, so the
   P4 lapse stresses compound with it. Off, `m = 1.0` and `x * 1.0 == x`.
   Driver evaluation (log): the cut in the declared rate is observable by policyholders,
   ties behaviour to the management action, needs no new scenario variable and differs
   across the eight paths once the rule is on (the rule reads `par_fund_return`, the only
   variable besides `expense_inflation_add` that differs by path; `roi`, `vroi`,
   `reference_forward` are identical on every path). A market rate above the credited rate
   would need a new per-path yield variable (question 3). Surrender value against asset
   share is invisible to policyholders and moves the opposite way to management actions.
   With the rule off the driver is identically zero, hence the validation in decision 1.

7. **No terminal-bonus rule in P5** (question 2). TVOG and the cost of guarantee exclude
   terminal bonus, so the rule would not serve the amendment's purpose; it would also
   change the central path (payout forced towards `payout_target x AS`), which breaks the
   inert-central property that anchors calibration and the TVOG central term, and it
   would make P3's payout-ratio supportability test circular.

8. **Outputs unchanged.** No output-schema entry is added (saved tables byte-identical).
   The new columns are kernel columns that tests and the tutorial read (question 4).

9. **Calibration solves the base rate with both switches forced off** (P3 decision 10
   projects the reserving and `mc` calibrations through `be` on flat paths at the
   valuation rate and the risk-free spot, where the rule would act). `r0` is the plan the
   rule departs from; on the `be` calibration path (central) the rule is inert anyway.

10. **Oracle reference.** `RunOptions` gains `bonus_rule: BonusRule | None = None` and
    `lapse_response: LapseResponse | None = None`. `None` runs today's code unchanged. With
    either set, the oracle uses a different algorithm from the kernel's monthly recurrence:
    it projects the staged pipeline with a per-step `be` rate schedule and lapse-multiplier
    schedule, walks the projected anniversaries in order, after each re-projection
    declares the next rate from that run's values at the month before the anniversary,
    holds it to the following anniversary and sets the multipliers from the month after,
    then re-projects. Causality makes one pass exact (no tolerance). `reserving` and `mc`
    read a separate static run (`be_static` values), and unit values use static
    decrements (decisions 3, 4).

## Global constraints

Formula modules import only the authoring API and other formula modules; one owner per
column, `@override`/`@on` for replacements; float64, IEEE, no fastmath; 1024-policy blocks;
no per-policy Python loops in the product; inputs validated before projection. Use
`avk.testing.parity`; never relax a tolerance. Every saved table stays byte-identical;
`parity_map.py` maps or explains every new column.

## Assumed names (P3 and P4 build them; their names win — record the mapping)

| Quantity | Name assumed here | Phase |
|---|---|---|
| Scenario library format and generator | `par_scenario_paths`, `avk scenarios` PAR generator, paths `central`, `equity_shift` (±), `crash`, `flat`, `fixed_income_shift` (±), `inflation` | P3 |
| Values at maturity, supportability (step 0, be) | `as_claim_at_maturity`, `payout_at_maturity`, `guarantee_at_maturity`, `payout_ratio`, `cost_of_guarantee`, `cost_of_smoothing` | P3 |
| Scenario summary and TVOG | `avk.runs.par_supportability`, `PARTICIPATING_supportability.csv`, `tvog`, `vif_after_tvog`, `mcev_after_tvog` | P3 |
| Calibration and grid | `avk.runs.par_calibration` / `par_calibrate` / `avk par calibrate`; `avk par sensitivities` | P3 |
| IFRS 17 columns | `i17_fcf`, `risk_adjustment`, `csm`, `loss_component`, `coverage_units`, `variable_fee_change` | P4 |
| Stress capital | `capital_sources()`, nine stresses via `mortality_mult`, `mortality_add`, `lapse_mult`, `expense_mult`, `inflation_add`, `equity_fall`, `interest_shift`; scopes `full`, `nonhedgeable`, `nonfinancial` | P4 |
| Oracle | `RunOptions(fund_returns=..., stress=k)`, `scenario_options(...)`, `Result.bonus`, `Result.scenarios`, `Result.mcev["tvog"]`, `Result.ifrs17`, `Result.risk_capital` | PO, P3, P4 |

If P4 makes the `mc` decrements differ from `be` under any stress (today both carry
`stress_on = 1`), decision 3's reuse fails: stop and report; the fallback is an explicit
20-column static decrement chain on `be`.

## Column contract

Gating: `dyn_bonus(t) = self.policy.B_dynamic_bonus == 1`, `dyn_lapses(t) =
self.policy.B_dynamic_lapses == 1`. "be" below is the default formula; the
`@on("reserving")` and `@on("mc")` variants are listed where they differ.

### Bonus (`bonus.py`)

| Column | Formula | Off-state |
|---|---|---|
| `rb_rate_static` | today's `rb_rate` expression with `rb_rate_basis` | new |
| `rb_open_static`, `rb_vesting_static`, `rb_vested_static`, `interim_bonus_static`, `death_benefit_static`, `guaranteed_benefit_static`, `maturity_benefit_static` | today's `rb_open` ... `maturity_benefit`, same operation order, reading `*_static` | equal to the originals bit for bit |
| `bonus_experience` | `(prev(as_close, OAS) - prev(as_expected, OAS)) / (SA + rb_open(t))`; reserving, mc: `0` | new |
| `rb_rate_prior` | `if_(t == 0, rb_rate_basis(t), prev(rb_rate_held, 0))` | new |
| `rb_rate_target` | `rb_rate_basis(t) + B_rule_sensitivity * bonus_experience(t)` | new |
| `rb_rate_change` | `B_rule_rate_step * floor(clip(rb_rate_target - rb_rate_prior, -B_rule_max_cut, B_rule_max_rise) / B_rule_rate_step + 0.5)` | new |
| `rb_rate_declared` | `clip(rb_rate_prior(t) + rb_rate_change(t), B_rule_rate_floor, B_rule_rate_cap)` | new |
| `rb_rate_held` | `if_(t == 0, rb_rate_basis(t), if_(bonus_vests(t), rb_rate_declared(t), rb_rate_prior(t)))`; reserving, mc: `rb_rate_basis(t)` | new |
| `rb_rate_applied` | `if_(dyn_bonus, rb_rate_held(t), rb_rate_basis(t))`; reserving, mc: `rb_rate_basis(t)` | `rb_rate_basis` |
| `rb_rate` | today's expression reading `rb_rate_applied` | unchanged bits |
| `rb_growth_index` | `prev(rb_growth_index, 1) * (1 + bonus_vests(t) * rb_rate(t))` | new |
| `rb_closed_form_dynamic` | `if_(dyn_bonus, (SA + Vested_Bonus) * rb_growth_index(t) - SA, rb_closed_form(t))` (check P18 with a dynamic rate) | new |

### Decrements (`decrements.py`)

| Column | Formula | Off-state |
|---|---|---|
| `bonus_cut` | `if_(t == 0, 0, rb_rate_basis(t) - prev(rb_rate_held, 0))` | new |
| `lapse_dyn_mult` | `if_(dyn_lapses, clip(1 + c_s * max(0, bonus_cut) - r_s * max(0, -bonus_cut), m_lo, m_hi), 1.0)`; reserving, mc: `1.0` | 1.0 |
| `lapse_annual` | `table[...] * lapse_factor(t) * lapse_dyn_mult(t)` (left to right) | x * 1.0 |
| `pup_surrender_monthly` | `1 - (1 - min(paid_up_surrender_rate * lapse_factor(t) * lapse_dyn_mult(t), 0.99)) ** (1/12)` | x * 1.0 |

Bindings: `dyn_lapse_cut_slope` (`c_s`), `dyn_lapse_rise_slope` (`r_s`),
`dyn_lapse_mult_floor` (`m_lo`), `dyn_lapse_mult_cap` (`m_hi`).

### Unit guarantee (`guarantee.py`)

| Column | Formula | Off-state |
|---|---|---|
| `upv_flow_source` | be: `at_basis("mc", unit_pv_flow)(t)`; reserving, mc: `unit_pv_flow(t)` | equal (mc == be) |
| `upv_lives_source` | be: `at_basis("mc", in_force_end)(t)`; reserving, mc: `in_force_end(t)` | equal |
| `unit_pv` | today's recursion reading the two sources | unchanged bits |

### Asset share (`asset_share.py`)

| Column | Formula | Off-state |
|---|---|---|
| `as_src_deaths`, `as_src_surrenders`, `as_src_lapses`, `as_src_maturities`, `as_src_lives`, `as_src_active` | default (reserving, mc): `at_basis("mc", x)`; `@on("be")`: `at_basis("be", x)` for `x` = deaths (active + paid-up), surrenders, `lapses_nv`, maturities, `in_force_end`, `active_share` | equal (mc == be) |
| `as_active_share`, `as_open_lives`, `as_q_death`, `as_q_surrender`, `as_q_lapse`, `as_q_maturity` | today's expressions reading the sources, same operation order | unchanged bits |
| `as_bonus_cost_static` | `rb_vesting_static(t) * unit_pv(t) * at_basis("mc", active_share)(t)` | equals `as_bonus_cost@be` |
| `as_death_benefit_reserving`, `as_guarantee_reserving`, `as_maturity_benefit_reserving`, `as_bonus_cost_reserving` | `at_basis("be", x_static)(t)` | unchanged bits |
| `bonus_ref_return` | `if_(t > 0, (1 + net_fund_return_annual(t)) ** (1/12) - 1, 0)` | new |
| `as_expected_before` | `prev(as_expected, OAS) + (as_before_return(t) - as_open(t))` | new |
| `as_expected` | `if_(t == 0, OAS, if_(maturity(t) or in_projection(t) == 0, 0, YB + YB * c - tax_rate * (YB * c)))`; reserving, mc: `0` | new |

### Surrender and paid-up (`surrender.py`, `paid_up.py`)

| Column | Formula | Off-state |
|---|---|---|
| `gsv_vested_bonus` | be: `rb_vested(t)`; reserving, mc: `at_basis("be", rb_vested_static)(t)` | equal |
| `gsv_pp`, `paid_up_benefit_pp` | today's expressions reading `gsv_vested_bonus` | unchanged bits |
| `pup_entry_bonus_mc` | `at_basis("be", rb_vested_static)(t)` | unchanged bits |

Everything downstream (cashflows, reserve, fund, estate, capital, MCEV, P3 supportability
and TVOG, P4 IFRS 17 and stress capital) is unchanged code that now reads dynamic `be`
values when a switch is on.

## Tasks

### Task 1: Baseline and the off-state fingerprint (before any code change)

**Files:** `tests/participating/p5_fingerprint.py` (generator),
`tests/participating/fixtures/p5_off_fingerprint.json`, `tests/participating/test_p5_off_state.py`.

- [ ] Run the default suite once (baseline count in the log).
- [ ] On the merged P4 code, generate a fingerprint: for the 27-policy parity book, every
  kernel column on every basis, SHA-256 of the float64 bytes, on the central path, the
  crash path, the low-for-long path and each of the nine P4 stresses. Commit the generator
  and the JSON.
- [ ] Test (red later, green at the end of Task 3 and every task after): with both switches
  0, every hash equals the fingerprint. New columns are ignored by name; no existing column
  may be missing. Commit; log.

### Task 2: Inputs, parameters and validation

**Files:** `features.py` (`BONUS_RATE_FIELDS` gains `dynamic_bonus` code (0, 1),
`rule_sensitivity` multiple (at least 0), `rule_max_cut`, `rule_max_rise`,
`rule_rate_floor`, `rule_rate_cap` rates, `rule_rate_step` positive rate, `dynamic_lapses`
code (0, 1)), `formulas.py` (`BONUS_FEATURES`, `PARAMETERS`), `bindings.py`,
`validation.py`, demo basis generator and `examples/demo/basis/par_bonus_rates.csv`,
`product_parameters.csv`; tests `tests/participating/test_par_validation.py`,
`test_par_catalogue.py`.

- [ ] Tests: field catalogue ties; each new field required with an exact message when
  missing; when `dynamic_bonus = 1`: `rule_rate_floor <= rule_rate_cap`, `rule_rate_floor
  <= r0 <= rule_rate_cap` for `rate_be` (and `rate_be_derived` under bonus mode 1),
  `rule_rate_step > 0`; `dynamic_lapses = 1` requires `dynamic_bonus = 1`; product
  parameters `dyn_lapse_mult_floor` in (0, 1], `dyn_lapse_mult_cap >= 1`, slopes >= 0.
- [ ] Demo values (invented): `rule_sensitivity 0.5`, `rule_max_cut 0.01`,
  `rule_max_rise 0.005`, `rule_rate_floor 0`, `rule_rate_cap 0.06`, `rule_rate_step 0.001`,
  both switches 0; `dyn_lapse_cut_slope 20`, `dyn_lapse_rise_slope 5`,
  `dyn_lapse_mult_floor 0.8`, `dyn_lapse_mult_cap 2.0`. Implement; the fingerprint test
  passes (fields read by nothing yet). Commit; log. Note for the orchestrator: the private
  reconciliation basis needs the new fields with switches 0.

### Task 3: Static sources and cross-basis rewiring (no behaviour change)

**Files:** `bonus.py`, `guarantee.py`, `asset_share.py`, `surrender.py`, `paid_up.py`;
tests `tests/participating/test_p5_static_sources.py`, `test_p5_off_state.py`.

- [ ] Tests: with switches 0, every `*_static` column equals its original on `be` bit for
  bit (`np.array_equal`); `mc` decrement columns equal `be` decrement columns bit for bit
  on the central and crash paths and under each P4 stress; the compiled product has no
  dependency of `unit_pv` on `be` decrements (inspect the IR: `restrict` to `unit_pv@be`
  contains no `be` decrement key).
- [ ] Implement the static shadow, the sources and the redirected reads (column contract).
  Fingerprint test green; oracle parity tests of P2a, P2b, P3, P4 green unchanged. Record
  the column count and cold compile time. Commit; log.

### Task 4: The bonus rule

**Files:** `bonus.py`, `asset_share.py`; tests `tests/participating/test_p5_bonus_rule.py`.

- [ ] Hand cases on a one-policy book with a supplied path (rate class tolerance), each
  checking `rb_rate_declared` at the anniversary: base 0.040, `lambda` 0.5, step 0.001,
  cut 0.01, rise 0.005, floor 0, cap 0.06 unless stated:
  - A cut capped: prior 0.040, `e = -0.030` -> target 0.025 -> change -0.010 -> 0.030.
  - B rise capped: prior 0.030, `e = +0.004` -> target 0.042 -> change +0.005 -> 0.035.
  - C quantised: prior 0.040, `e = -0.0035` -> raw -0.00175 -> -0.002 -> 0.038.
  - D floor: base 0.010, prior 0.004, `e = -0.040` -> change -0.010 -> 0 (floor).
  - E cap: cap 0.055, base 0.050, prior 0.054, `e = +0.020` -> change +0.005 -> 0.055.
  - F inert: `|lambda e| < q/2` -> rate equal to the prior exactly.
  Construct `e` by choosing the opening asset share and path; assert `bonus_experience`
  against the hand value first.
- [ ] Hand case for `as_expected`: two months, opening 1000, month-1 movement +90,
  reference monthly 0.005, path 0.002, tax 0.1: `Y(1) = 1094.905`, `AS(1) = 1091.962`.
- [ ] Held rate between anniversaries; interim bonus at the held rate; anniversary month
  at the new rate; paid-up and out-of-term policies never declare; `rb_closed_form_dynamic`
  equals `rb_vested` every month (P18 with a dynamic rate).
- [ ] Inert properties (bit for bit on every column of every basis): rule on with
  `rule_sensitivity 0`; rule on, central path, demo book (the fingerprint's central
  hashes); `reserving` and `mc` columns identical with the rule on, any path.
- [ ] Direction: on the crash and low-for-long paths the declared rate falls below `r0` at
  some anniversary for a mid-duration policy, and `rb_vested` at maturity is lower than
  with the rule off; on equity-up it rises, never above the cap. Implement; commit; log.

### Task 5: Dynamic lapses

**Files:** `decrements.py`; tests `tests/participating/test_p5_dynamic_lapses.py`.

- [ ] Hand cases with slopes 20 and 5, floor 0.8, cap 2.0: cut 0.01 -> 1.2; cut 0.06 ->
  2.0 (cap); rise 0.05 (`u = -0.05`) -> 0.8 (floor); annual 0.05 with factor 1 and
  multiplier 1.2, annual mode -> per-instalment 0.06; paid-up surrender rate times the
  multiplier and the 0.99 cap; a lapse stress compounds (`lapse_mult 1.2` x `m 1.2`).
- [ ] The multiplier reads the held rate of the previous month (a cut at month 12 acts from
  month 13); with the rule on and lapses off, decrements equal the static ones bit for bit;
  with slopes 0, bit for bit; `reserving` and `mc` decrements never move.
- [ ] The driver differs across the eight demo paths for a mid-duration policy (at least
  the crash, equity-down and low-for-long paths give a multiplier above 1 at some month).
  Implement; commit; log.

### Task 6: Oracle extension and kernel parity

**Files:** `tests/participating/oracle.py`, `tests/participating/test_oracle_selfcheck.py`,
`tests/participating/parity_map.py`, `tests/participating/test_kernel_parity_p5.py`.

- [ ] Oracle (decision 10): `BonusRule(sensitivity, max_cut, max_rise, floor, cap, step)`,
  `LapseResponse(cut_slope, rise_slope, floor, cap)`; per-step `be` rate and multiplier
  schedules in the bonus and decrement stages; `be_static` values for the reserving and
  `mc` reads and static decrements for unit values; its own `Y` accumulation; monthly
  sheet columns `declared_rate`, `experience`, `lapse_multiplier`, `expected_share`.
  Write it in the oracle's style, independently of the kernel's formulas.
- [ ] Oracle self-checks: default options give results equal (`==`) to today's on the
  parity book (no branch taken); a rule with sensitivity 0 and a response with slopes 0
  give every monthly value equal (`==`) to the default (exercises the re-projection loop);
  the hand cases A to F through `project`.
- [ ] Map every new kernel column to an oracle column or explain it in the unmapped list.
- [ ] Parity book: 8 policies chosen for mechanisms (new business, mid-duration, near
  maturity, limited pay after its term, paid-up, monthly mode, guarantee-biting, bonus
  mode 1) on the central, crash, low-for-long and equity-up paths and the equity stress,
  rule on with lapses off and with lapses on; every column on every basis through
  `parity_check` with the CLAUDE.md classes. Mark the test `slow` if it exceeds 60 s.
  Record maxima in the log. Commit; log.

### Task 7: Interactions with P3 and P4

**Files:** `src/avk/runs/par_calibration.py`, tests `tests/participating/test_p5_interactions.py`.

- [ ] Calibration (decision 9): the solver's one-policy book sets both switches to 0; test
  that the three solved rates are identical (`==`) with the demo switches on or off.
- [ ] Supportability and scenario summary: run on the eight-path demo library on a
  200-policy demo slice with the rule on and off: per-path cost columns follow the kernel;
  central path values identical; **TVOG falls** (`tvog_on < tvog_off`) and every adverse
  path's mean cost of guarantee is at most the rule-off value; P10 and P11 still reported.
  With lapses also on, assert the central path is unchanged and report the TVOG change
  (sign not asserted).
- [ ] Sensitivity grid runs with the switches as configured; its base row equals the
  Valuation run; record in the log whether the investment-return rows move the reference
  return (rule inert) or only the path (rule responds).
- [ ] IFRS 17: with the rule on, P22 to P26 and P13 still hold on the parity book;
  coverage units follow the dynamic vested bonus.
- [ ] Stress capital: each stressed liability is computed with the actions on; the equity
  stress capital with the rule on is at most the rule-off value on the demo slice; nesting
  of scopes holds; report the module changes in the log. Commit; log.

### Task 8: Invariance, JIT, performance

- [ ] Batch sizes 1, 7, 40 and threads 1, 4: every column bit-identical with both switches
  on (crash path). `NUMBA_DISABLE_JIT=1` on `test_p5_bonus_rule.py` and
  `test_p5_dynamic_lapses.py`. Record compile time, column count and the 1,000-policy
  Valuation time with switches off and on.

### Task 9: Demo, documentation, checks

**Files:** demo generator (a dynamic example basis written beside the demo basis, both
switches 1 for every variant; name per the generator's conventions, for example
`examples/demo/basis_par_dynamic/` holding only the two edited tables over the demo
basis, if the run layer supports layered bases, otherwise a full copy), a demo config
`participating_dynamic` for the Valuation and supportability runs,
`docs/products/participating.md`, `CHANGELOG.md`, `docs/reference` (generated),
`tests/regression/test_demo_suite.py` (only if a mode is added).

- [ ] The saved demo keeps both switches 0: every saved table and the manifest unchanged.
- [ ] Product page section "Management actions and dynamic policyholder behaviour": the
  rule and its parameters, the experience measure and why, the lapse multiplier, the
  static-sources rule (reserving and `mc` never see dynamic values), the declaration
  cost on expected decrements, the inert central path, calibration with switches off,
  effects on supportability, TVOG, IFRS 17 and stress capital, and the limits (no
  terminal-bonus rule, `mc` unchanged). A worked example on the dynamic demo config with
  the eight-path TVOG on and off.
- [ ] `CHANGELOG.md`; `uv run python scripts/generate_reference.py` and `--check`.
- [ ] Every CLAUDE.md check and `uv run pytest -m slow`. Final report in the log.

## Checks owned here

The off-state fingerprint; static sources equal originals; P18 with a dynamic rate; the
rule and multiplier hand cases; inert central path; TVOG direction; calibration
independence; invariance and the JIT guard.

## Done when

Every test and check passes; with switches off every column is bit-identical to the P4
merge and every saved table byte-identical; with switches on the kernel agrees with the
extended oracle on the P5 parity book within the CLAUDE.md tolerances; TVOG falls on the
demo with the rule on; documentation and reference are current.

## Files touched, saved-table effect, cautions

- Files: as listed per task; no run-layer change except the calibration's switch override.
- Saved tables: none change; no new saved table (question 5).
- Compile: about 35 new columns per basis (9 static bonus, 7 rule, 2 expected-share,
  8 sources, 2 unit-guarantee sources, 4 lapse and surrender, misc.); expect a few
  seconds more cold compile. The `be` decrements and asset share become one forward pass
  through `prev` links; if the scheduler rejects or splits it, stop and report.
- Memory: one heavy test run at a time; the TVOG and stress tests use a 200-policy slice.
- Merge order: P3 and P4 add product parameters and output columns; rebase on the P4
  merge, never on a P3 or P4 branch.

## Questions for the maintainer (default)

1. Apply the features on `mc` too? On the certainty-equivalent path they are inactive by
   construction (own reference) or bias `mc` down (central reference, and it needs a
   20-column static decrement chain). Default: `be` only; `mc` unchanged; actions reach
   MCEV through TVOG.
2. Terminal-bonus rule (payout towards `payout_target x AS` within a band)? Default: not
   in P5 (decision 7); a later `tb_mode` can add it.
3. Lapse driver: the bonus cut (default). A market-rate-above-credited-rate driver needs a
   per-path yield variable (for example `par_market_yield`) in the P3 library; a later
   phase can add it as a second term.
4. Output diagnostics (declared rate, experience measure, lapse multiplier) in the monthly
   output? That changes the saved-table schema. Default: not in P5; propose for the
   annual analysis view in PF.
5. A saved table for the dynamic demo? Default: no; the worked example and the direction
   tests cover it.
6. Declared-rate step `q = 0.001` (one per mille), also making the central path exact.
   Default: as stated.
7. Declaration cost valued on expected (static) decrements (decision 4). Default: yes.
