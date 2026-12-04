# PAR P4: IFRS 17 (variable fee approach) and stress capital — implementation plan

> **For agentic workers:** implement this plan task by task, test first, inline (no
> sub-agents). Steps use checkbox (`- [ ]`) syntax. Codex: leave changes uncommitted.

**Goal:** Design 5.16. Kernel IFRS 17 columns for PARTICIPATING (fulfilment cashflows by two
algorithms, cost-of-capital risk adjustment with unwind and release, coverage units, CSM
moved by the change in the entity's one-ninth share, loss component, insurance revenue,
service result, finance expense); the IFRS17 run measuring PARTICIPATING under VFA through
optional grid keys that leave every other product byte-identical; grouping by cohort and
profitability with the 1%-of-sum-assured test; StressCapital for PARTICIPATING with nine
stresses, module aggregation and three nested scopes. Checks P13, P22 to P26 and P30.

**Prerequisites:** P3 merged. Cut `par/p4-ifrs17-stress`. Read `par-p2a-log.md`,
`par-p2b-log.md`, `par-p3-log.md` (names as built), the UL P5 plan and log (the seams this
plan reuses: `measurement_model`, `capital_sources()`, the VFA port map and the optional
`measurement()` grid keys), `src/avk/runs/{ifrs17,ifrs17_settings,stress_capital,stresses,capital_settings,cases}.py`
and `src/avk/model/measures/{ifrs17,stress}.py`.

**Spec:** design 5.16 and 6; the workbook's IFRS17 and RiskCapital sheets through their
private column maps (read; never copy text, tags or headers into the repository).

## Assumptions about P1, P2a, P2b, P3 (their names win; record the mapping)

| Quantity | Name assumed here |
|---|---|
| Best-estimate net outgo per month, start items carried to month end at the be rate (P2b cashflows) | `net_outgo` (be): `start_net + start_interest + end_net` |
| Risk-free monthly forward and discount factor (mc basis) | `disc_rate@mc`, `discount_factor@mc` |
| Fund return on the selected path (be) | `fund_return@be` (P2a) |
| One-ninth transfer per policy in force, be | `sh_transfer_if@be` (P2b) |
| Surrender outgo, be | `surrender_outgo@be` (P2b) |
| Death sum assured, vested bonus, maturity benefit (be) | `sa_on_death`, `rb_vested`, `maturity_benefit` (P2a) |
| Opening lives in force | `lives_serviced` (P2b) |
| Non-hedgeable driver and its step-1 value | `nh_driver`, `nh_driver_t1` (P2b) |
| Cost-of-capital rate, risk-adjustment discount rate | `ra_coc_rate` (P2b), `ra_discount_rate` (new parameter if P1 lacks it) |
| Coverage-unit basis switch | `coverage_unit_basis` (0 or 1) |
| Issue cohort and IFRS 17 profitability field | `Issue_Cohort`, `IFRS17_Profitability` (P1 demo book) |
| Stress sizes | P1 basis file `par_stress_sizes` (nine named rows) |

## Oracle usage in this plan

The oracle API is as in the P2a plan, Task 7. This plan uses:
- `Result.monthly["ifrs17"][...]` (columns `in_force`, `discount_factor`, `outgo`,
  `fulfilment_cashflows`, `fulfilment_sum`, `fulfilment_unwind`, `risk_requirement`,
  `risk_charge`, `risk_adjustment`, `risk_unwind`, `risk_release`, `benefit_measure`,
  `coverage_units`, `remaining_units_pv`, `release_fraction`, `opening_csm`,
  `variable_fee_change`, `csm_before_release`, `csm_release`, `csm`, `opening_loss`,
  `loss`, `remaining_coverage`, `claims_and_expenses`, `investment_component`,
  `claims_in_revenue`, `revenue`, `service_expense`, `service_result`, `finance_expense`)
  and the step-0 block `Result.ifrs17` (`fulfilment_cashflows`, `risk_adjustment`,
  `recognition_margin`, `csm`, `loss`, `coverage_units`, `total_csm_release`, `cohort`,
  `bucket`, and its checks).
- `RunOptions(stress=k)` for k = 1 to 9 (the stressed be liability per policy at step 0) and
  `Result.risk_capital` (`liabilities`, `increases`, `modules`, `undiversified`,
  `diversified`, `diversification_benefit`, `nonhedgeable`, `nonfinancial`).
- `RunOptions(coverage_basis=...)` for both coverage-unit bases.
- `oracle.group_inputs(results)` for the group-level CSM and loss component.

**Live formulas are the reference.** The PO log found that the workbook's stored risk
adjustment (and the stored CRNHR, TVOG and VIF) differ from its live formulas. The kernel is
compared with the oracle's live values; never with a stored table. The IFRS 17 group
differences the PO log lists are downstream of the stored risk adjustment and vanish on live
values.

## Decisions (made here; record any deviation in the log)

1. **IFRS 17 lives in the kernel and the run reads it.** The workbook's fulfilment cashflows
   carry start-of-month items to month end at the be rate and then discount at risk-free,
   and its risk adjustment is a cost of capital on a run-off requirement. Neither is the
   run's generic measure, so the product computes them and supplies optional grid keys to
   `measurement()`; every other product's output is byte-identical (UL P5 seam rule:
   branch on the key's presence, never add a zero).
2. **Measurement model VFA**, `PARTICIPATING` factory `measurement_model = "VFA"`;
   underlying items are the asset share in force (be), the entity's share is the one-ninth
   transfer. No locked-in curve (UL P5 decision 2).
3. **Risk adjustment.** Non-financial requirement at step 1 is `nf_capital_flat +
   nf_capital_ratio x nh_driver_t1` (P2b decision 7 for CRNHR, the same convention), run off
   on `nh_driver(t) / nh_driver_t1`. The stress-based per-policy figure from StressCapital
   (scope `nonfinancial`) is reported beside it; feeding it into the measurement is the
   question below (two-stage run). Parity uses the ratio form of the P2b plan against
   `risk_capital["nonfinancial"]`.
4. **Coverage units.** Basis 0: `(sa_on_death + rb_vested) x lives_serviced` on be. Basis 1:
   the workbook reads the maturity benefit, which is nil before the maturity month, so units
   are nil until maturity and the CSM is released almost entirely at maturity. The kernel
   implements both as the workbook does; the design's wording ("including terminal bonus")
   is a question. Default demo basis 0.
5. **CSM accretion at the fund return** (the change in the entity's share for a VFA
   contract whose share is a fixed fraction of the fund's surplus): `variable_fee_change =
   prev(csm) x fund_return`. The loss component accretes the same way and is released by
   the same ratio.
6. **Grouping.** Cohort from `Issue_Cohort`. Profitability for new business: onerous when
   the recognition margin `-(FCF + RA)` at step 0 is negative; no significant possibility
   when it is at least `nsp_threshold x Sum_Assured` (product parameter, workbook 0.01);
   otherwise other. In force: the policy's `IFRS17_Profitability` field (the run's
   existing rule). The group's CSM and loss come from the summed margin, floored at group
   level (`max(0, m)`, `max(0, -m)`), never from summed per-policy CSMs (P30).
7. **Run seam for profitability.** A new optional factory hook
   `nsp_threshold: tuple[str, float] | None = None` (policy field and fraction). When set,
   recognised new business with margin at least the threshold is
   `no_significant_possibility`. Default `None`: the existing classification, byte-identical.
8. **Stress capital on the be liability.** `capital_sources()` maps `bel_pp ->
   liability_pp` and `bel -> liability_if` on `be`, `sv -> sv_pp`, lives and premium on
   `be`. Nine stresses as stress-table rows (method `revaluation`), each a case shock:
   - mortality level: `mortality_mult = 1 + s1`;
   - catastrophe: `mortality_add = s2` (absolute annual rate) in the first 12 months;
   - discontinuance up and down: `lapse_mult = 1 + s3`, `1 - s4`, paid-up lapse included;
   - expense level: `expense_mult = 1 + s5`;
   - expense inflation: `inflation_add = s6`;
   - equity: `equity_fall = s7` (P2a: step-1 return less `s7 x w_e` on the be path);
   - interest up and down: a parallel shift `+-s8`, `+-s9` of the risk-free and be discount
     curves, not of the valuation rate (workbook convention, recorded in the product page).
   Capital per stress at step 0 is `max(0, stressed liability - base liability)` per policy.
   If any shock above is not in `supported_shocks`, add it there and to the case machinery
   with a test, keeping other products unchanged.
9. **Module aggregation**, then correlation. Modules: mortality `sqrt(level^2 + cat^2)`,
   discontinuance `max(up, down)`, expense `level + inflation`, equity, interest
   `max(up, down)`. Diversified = `sqrt(m' C m)` with the 5x5 correlation preset
   `par_correlations`. If `capital_settings` cannot express a within-module rule, add an
   optional `Module` and `Module_Rule` (`root_sum_square`, `max`, `sum`) to the stress table;
   absent, behaviour is unchanged.
10. **Three nested scopes**, each a stress set in the demo config: `full` (all nine, held by
    the shareholder), `nonhedgeable` (without interest: CRNHR), `nonfinancial` (without
    interest and equity: risk adjustment). Each scope reports undiversified, diversified and
    the diversification benefit per policy and in total.
11. **Per-policy capital outputs** (seriatim step 0): the nine increases, five modules and
    three diversified figures. Aggregate as the run already writes.

## Global constraints

Formula modules import only the authoring API and other formula modules; no I/O in the
model; one owner per column, `@override` for replacements; float64, no fastmath; fixed
1024-policy reduction blocks. Use `avk.testing.parity`. Never relax a tolerance. Existing
saved tables stay byte-identical; new PARTICIPATING capital and measurement tables await
maintainer approval.

## Column contract

### Task 1 module: IFRS 17 (`ifrs17.py`; be and mc inputs, compiled once)

Bindings: `ra_coc_rate`, `ra_discount_rate`, `nf_capital_flat`, `nf_capital_ratio`,
`coverage_unit_basis`, `nsp_threshold`. `rf(t) = at_basis("mc", self.disc_rate)(t)`,
`v(t) = at_basis("mc", self.discount_factor)(t)`, `lives(t) =
at_basis("be", self.lives_serviced)(t)`. Every flow is nil at step 0; t is the month end.

| Column | Formula (AVK) | Oracle `ifrs17` | Pinned by |
|---|---|---|---|
| `i17_outgo` | `at_basis("be", self.net_outgo)(t)` | `outgo` | oracle |
| `i17_fcf` | `(nxt(self.i17_fcf, 0) + nxt(self.i17_outgo, 0)) / (1 + nxt(self.i17_rf, 0))` | `fulfilment_cashflows` | oracle; backward |
| `i17_rf` | `rf(t)` | — | — |
| `i17_fcf_direct` | `if_(v(t) <= 0, 0, nxt(self.i17_pv_outgo_from, 0) / v(t))`, with `i17_pv_outgo_from(t) = i17_outgo(t) * v(t) + nxt(self.i17_pv_outgo_from, 0)` | `fulfilment_sum` | P22: equals `i17_fcf` (value class) every month |
| `i17_fcf_unwind` | `(t > 0) * prev(self.i17_fcf, 0) * rf(t)` | `fulfilment_unwind` | oracle |
| `nf_capital_t1` | `self.nf_capital_flat + self.nf_capital_ratio * nh_driver_t1(t)` | step-1 requirement | ratio form |
| `nf_requirement` | `if_(nh_driver_t1(t) <= 0, 0, nf_capital_t1(t) * nh_driver(t) / max(nh_driver_t1(t), 1e-300))` | `risk_requirement` | oracle (ratio form) |
| `ra_charge` | `(t > 0) * prev(self.nf_requirement, 0) * self.ra_coc_rate / 12` | `risk_charge` | oracle |
| `ra_monthly_rate` | `(1 + self.ra_discount_rate) ** (1 / 12) - 1` | — | — |
| `risk_adjustment` | `(nxt(self.risk_adjustment, 0) + nxt(self.ra_charge, 0)) / (1 + ra_monthly_rate(t))` | `risk_adjustment` | oracle; backward |
| `ra_unwind` | `(t > 0) * prev(self.risk_adjustment, 0) * ra_monthly_rate(t)` | `risk_unwind` | oracle |
| `ra_release` | `(t > 0) * (prev(self.risk_adjustment, 0) + ra_unwind(t) - risk_adjustment(t))` | `risk_release` | P23: equals `ra_charge` |
| `benefit_measure` | `if_(self.coverage_unit_basis == 0, at_basis("be", self.sa_on_death)(t) + at_basis("be", self.rb_vested)(t), at_basis("be", self.maturity_benefit)(t))` | `benefit_measure` | oracle, both bases |
| `coverage_units` (`@override` of P2b's port) | `(t > 0) * benefit_measure(t) * lives(t)` | `coverage_units` | oracle |
| `units_pv_from` | `coverage_units(t) * v(t) + nxt(self.units_pv_from, 0)` | — | — |
| `remaining_units_pv` | `if_(v(t) <= 0, 0, units_pv_from(t) / v(t))` | `remaining_units_pv` | oracle |
| `release_fraction` | `if_(remaining_units_pv(t) <= 0, 0, coverage_units(t) / max(remaining_units_pv(t), 1e-300))` | `release_fraction` | oracle |
| `recognition_margin` | `-(i17_fcf(t) + risk_adjustment(t))` (read at step 0) | `Result.ifrs17["recognition_margin"]` | oracle |
| `variable_fee_change` | `(t > 0) * prev(self.csm, 0) * at_basis("be", self.fund_return)(t)` | `variable_fee_change` | oracle |
| `csm_before_release` | `if_(t == 0, max(0, recognition_margin(t)), prev(self.csm, 0) + variable_fee_change(t))` | `csm_before_release` | oracle |
| `csm_release` | `(t > 0) * csm_before_release(t) * release_fraction(t)` | `csm_release` | oracle |
| `csm` | `csm_before_release(t) - csm_release(t)` | `csm` | oracle; P26 nil after coverage |
| `loss_component` | `if_(t == 0, max(0, -recognition_margin(t)), max(0, prev(self.loss_component, 0) * (1 + at_basis("be", self.fund_return)(t)) * (1 - release_fraction(t))))` | `loss` | oracle; P25 `csm x loss == 0` |
| `lrc` | `i17_fcf(t) + risk_adjustment(t) + csm(t)` | `remaining_coverage` | P13: at step 0 equals `loss_component` when onerous |
| `investment_component` | `at_basis("be", self.surrender_outgo)(t)` | `investment_component` | oracle |
| `claims_and_expenses` | `i17_outgo(t) + at_basis("be", self.premium_income)(t)` (outgo before premiums) | `claims_and_expenses` | oracle |
| `claims_in_revenue` | `claims_and_expenses(t) - investment_component(t)` | `claims_in_revenue` | oracle |
| `insurance_revenue` | `claims_in_revenue(t) + ra_release(t) + csm_release(t)` | `revenue` | oracle |
| `service_expense` | `claims_in_revenue(t)` | `service_expense` | oracle |
| `service_result` | `insurance_revenue(t) - service_expense(t)` | `service_result` | P24: equals `ra_release + csm_release` |
| `finance_expense` | `i17_fcf_unwind(t) + ra_unwind(t) + variable_fee_change(t)` | `finance_expense` | oracle |
| `profitability_code` | `if_(recognition_margin(t) < 0, 0, if_(recognition_margin(t) >= self.nsp_threshold * self.policy.Sum_Assured, 1, 2))` (0 onerous, 1 no significant possibility, 2 other) | `Result.ifrs17["bucket"]` | oracle (identifier) |

The `@override` of `coverage_units` replaces P2b's placeholder (P2b decision 9). Where the
oracle's arithmetic differs from a row above in operation order, the oracle (the live
workbook) wins: change the row, log it, and keep the formula in your own words.

Optional measurement grid keys the factory exposes (Task 3): `fcf_end` (`i17_outgo`,
end-timed, already including the start items carried at the be rate), `risk_adjustment`
(`risk_adjustment`), `csm_accretion_rate` (`fund_return@be`), `coverage` (`coverage_units`).

### Task 4 module: stress columns (factory and stress tables; no new formulas)

Capital sources only (decision 8). The equity and interest stresses act through P2a's
`equity_fall` run parameter and the curve shifts the case machinery applies.

## Tasks

### Task 1: IFRS 17 kernel columns

**Files:** `src/avk/products/participating/ifrs17.py`, `products.py` (compose),
`output_columns.py` (seriatim step 0: FCF, RA, margin, CSM, loss, profitability code);
tests `tests/participating/test_ifrs17_columns.py`.

- [ ] Tests: hand case of three months for every column; P22 (two algorithms) every month on
  the parity book; P23; P24; P25; P26; P13 day one; coverage basis 0 and 1; a policy
  that is onerous and one that is no-significant-possibility on the demo basis.
- [ ] Implement. Commit; log.

### Task 2: Oracle parity of the IFRS 17 columns

**Files:** `tests/participating/parity_map.py` (extend), `tests/participating/test_kernel_parity_p4.py`.

- [ ] Map every column of Task 1 to its `ifrs17` oracle column. Run the parity book on the
  central path and with `RunOptions(coverage_basis=1)`. Compare every month with
  `parity_check`; RA, its charge, requirement, release and unwind in the ratio form
  (`/ nf_capital_t1` against `/ risk_capital["nonfinancial"]`); every column downstream of
  the RA (FCF plus RA, margin, CSM, loss, LRC, revenue) on a one-policy run with
  `nf_capital_flat` set to the oracle's figure and ratio 0, for every policy of the parity
  book (a loop of one-policy kernel runs in the test is acceptable here).
- [ ] Record maxima in the log.

### Task 3: VFA measurement through optional grid keys

**Files:** `src/avk/model/measures/ifrs17.py`, `src/avk/runs/ifrs17.py` (`PORTS["VFA"]`
gains the PAR keys only when the factory lists them), `src/avk/products/registry.py`
(`nsp_threshold`, a `measurement_keys()` hook defaulting to `()`),
`src/avk/products/participating/factory.py`; tests `tests/runs/test_measurement_seams.py`
(extend), `tests/participating/test_ifrs17_run.py`.

- [ ] Seam tests first: for every other product, `measurement()` and the IFRS17 run output
  with the new code equal today's with `np.array_equal`; the saved IFRS 17 tables are
  byte-identical.
- [ ] `measurement()` with `fcf_end` present: the current BEL is the PV of `fcf_end` with end
  timing; with `risk_adjustment` present: `ra_current` is it; with `csm_accretion_rate`
  present: the roll-forward accretes the CSM at it. Each key enters only when present.
- [ ] PAR IFRS17 run on the demo book: per policy, the run's BEL, RA and CSM at recognition
  equal the kernel's `i17_fcf`, `risk_adjustment`, `csm` at step 0; groups by cohort and
  profitability (decision 6); group CSM and loss equal `oracle.group_inputs` on the parity
  book (P30).
- [ ] Implement. Commit; log.

### Task 4: StressCapital for PARTICIPATING

**Files:** `src/avk/products/participating/factory.py` (`capital_sources`,
`supported_shocks`, run types), `src/avk/runs/{stresses,capital_settings,stress_capital,cases}.py`
(only if decision 9 or a missing shock needs it), demo `capital.json`, stress and
correlation tables; tests `tests/participating/test_stress_capital.py`.

- [ ] Tests: each stress moves only its assumption (one hand check each); capital per stress
  is non-negative; discontinuance takes the larger of up and down; mortality module is the
  root sum of squares; diversified at most the undiversified sum; scopes nested (full >=
  nonhedgeable >= nonfinancial per policy); batch and thread invariance.
- [ ] Oracle parity per policy: the nine stressed liabilities against
  `oracle.project(..., RunOptions(stress=k)).monthly["cashflows_be"]["liability_per_policy"][0]`,
  the increases, modules, undiversified, diversified and benefit against
  `Result.risk_capital`, with `fixed_stress_liabilities` unset.
- [ ] Every other product's StressCapital output byte-identical.
- [ ] Implement. Commit; log.

### Task 5: Invariance and the JIT guard

- [ ] Batch sizes 1, 7, 40 and threads 1, 4: IFRS 17 columns and capital outputs
  bit-identical. `NUMBA_DISABLE_JIT=1` on `test_ifrs17_columns.py`. Record compile time and
  the 1,000-policy run time of the IFRS17 and StressCapital runs.

### Task 6: Demo saved results

**Files:** `src/avk/testing/demo.py` (`PRODUCT_MODES["PARTICIPATING"] = ("valuation",
"capital", "measurement")`), demo configs, `tests/regression/test_demo_suite.py`,
`tests/saved/demo/10000/PARTICIPATING/{capital,measurement}/*`, the manifest.

- [ ] Generate only the new PARTICIPATING modes at 10,000; only new manifest entries; every
  existing hash unchanged.
- [ ] Explanation in the log: totals of FCF, RA, CSM, loss by group; counts per
  profitability bucket; capital per stress, module and scope; why each sign is what it is.
- [ ] **Stop before committing the saved tables. The orchestrator obtains maintainer
  approval.** Commit the code; log.

### Task 7: Documentation and checks

- [ ] `docs/products/participating.md` (IFRS 17: VFA, timing of the FCF, RA by cost of
  capital and its capital convention, coverage units and the basis 1 caveat, CSM accretion,
  grouping; stress capital: stresses, modules, scopes, the interest convention; the stored
  versus live workbook findings), `CHANGELOG.md`, generated reference.
- [ ] Every CLAUDE.md check and `uv run pytest -m slow`. Final report in the log.

## Checks of design section 6 owned here

P13, P22, P23, P24, P25, P26, P30, and the capital nesting.

## Done when

Every test and check passes; every IFRS 17 column and capital figure agrees with the
oracle's live values; other products' outputs are byte-identical; PARTICIPATING capital and
measurement tables at 10k await approval.

## Files touched, outputs added, saved-table effect, cautions

- Files: as listed per task; run-layer changes are optional seams only.
- Outputs: seriatim IFRS 17 step-0 columns and per-policy capital columns; new
  `PARTICIPATING/{capital,measurement}` tables.
- Saved tables: valuation tables of PARTICIPATING gain the IFRS 17 seriatim columns
  (regenerate, prove earlier columns bit-identical, approval); other products unchanged.
- Memory and runtime: nine stressed projections plus base per StressCapital run (ten kernel
  passes); the IFRS 17 backward columns add three `nxt` recursions; grids are per block of
  1024, so memory follows the existing capital run. The parity test's one-policy loop is
  test-only.

## Questions for the maintainer (default)

1. Coverage-unit basis 1: the workbook uses the maturity benefit (nil before maturity), the
   design says the benefit including terminal bonus. Default: implement the workbook;
   the product page warns; a third basis can follow.
2. Two-stage capital: feed StressCapital's per-policy non-financial (RA) and non-hedgeable
   (CRNHR) requirements into the measurement and the MCEV? Default: no; flat plus ratio
   parameters now, a two-stage option later.
3. Stored versus live risk adjustment: the workbook's stored RA differs from its live
   formula (PO log). Default: live formula.
4. The interest stress does not move the valuation rate (workbook). Default: keep, document.
5. The no-significant-possibility threshold at 1% of sum assured is a product parameter.
   Default: `nsp_threshold = 0.01` on `Sum_Assured`.
