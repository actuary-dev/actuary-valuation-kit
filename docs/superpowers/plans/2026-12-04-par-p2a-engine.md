# PAR P2a: engine core (clocks, bonus, decrements, paid-up stock, asset share, unit guarantee, surrender values) — implementation plan

> **For agentic workers:** implement this plan task by task, test first, inline (no
> sub-agents). Steps use checkbox (`- [ ]`) syntax for tracking. Codex: leave changes
> uncommitted; the orchestrator commits after review. Claude: commit on your branch at
> every green task.

**Goal:** The PARTICIPATING kernel computes, per policy and month, on the three bases
`reserving`, `be` and `mc`, every quantity of design sections 5.5 to 5.10: the two clocks
and flags, the bonus roll-forward, the decrements and the paid-up stock, the asset share
ladder on the central, selected and market-consistent paths, the present value of a unit of
guarantee and the cost of a declaration with the 90:10 split, and the surrender values. Every
column agrees with the independent scalar oracle (`tests/participating/oracle.py`) on a
parity book within the CLAUDE.md tolerances, and every workbook check these sheets own
(P1, P2, P3, P6 at contract level, P12, P16, P17, P18) is a test.

**Architecture:** Formula components in `src/avk/products/participating/` composed into the
`Participating` product class that P1 created. Each component is a `Component` with
`REQUIRES`, bindings as class attributes and one `return` per column. Basis differences are
`by_basis` bindings and `@on` overrides; reads of another basis are `at_basis`. Backward
recursions use `nxt`. No output entries are added in P2a: the columns are reached through
`project(..., OutputRequest(diagnostics=True))` grids, as the UL tests do. P2b adds the output
schema.

**Tech stack:** Python 3.13, the AVK formula language (`avk.model.lang`), numba kernels,
pytest, uv.

**Spec:** `docs/superpowers/specs/2026-12-04-participating-product-design.md` sections 4, 5.1
to 5.10, 5.13, 6 and 9. The workbook column maps in `C:\avkwt\_ref\par\dump\colmap_<Sheet>.txt`
for sheets BonusRollForward, Decrements, PaidUp, AssetShare, BonusCost, SurrenderValues and
YieldCurves are the arithmetic this phase reproduces; the column letters below point into
them. They are private: read them, never copy their text, headers or name tags into the
repository.

**Prerequisites:** P1 and PO are merged into `feature/participating`. Cut `par/p2a-engine`
from it. Read `par-p1-log.md` and `par-po-log.md` first (P1's names, PO's oracle API and its
reconciliation table).

## Assumptions about P1 (check them first; P1's names win)

P1 had not committed when this plan was written. The names below are this plan's
assumptions. Task 1 compares them with P1's `bindings.py`, `features.py`, factory
assumption spec and preparation. Where P1 differs, use P1's name everywhere in this plan and
record the mapping in `par-p2a-log.md`. Where P1 lacks a field or binding this plan needs,
add it in P1's style (feature rule, preparation derivation, assumption spec entry, a
validation test) and record it.

| Meaning | Assumed name | Kind |
|---|---|---|
| Policy term, premium term (years) | `Policy_Term`, `Premium_Payment_Term` | policy field |
| Premium frequency (1, 2, 4, 12); annualised premium; sum assured | `Premium_Frequency`, `Annualised_Premium`, `Sum_Assured` | policy field |
| Entry age; gender code (1 female); smoker code (1 smoker); EMR | `Age_at_Policy_Start`, `Gender_Code`, `Smoker_Code`, `EMR` | policy field |
| Flat extra per mille a year, and its term in years | `Flat_Extra`, `Flat_Extra_Term` | policy field |
| Status: 0 in force, 1 reduced paid-up, 2 revived | `Policy_Status` | policy field |
| Paid-up sum assured (status 1, else 0) | `Paid_Up_Sum_Assured` | policy field |
| Premiums paid to date; vested bonus; opening asset share | `Premiums_Paid_To_Date`, `Vested_Reversionary_Bonus`, `Opening_Asset_Share` | policy field |
| Duration in months at the valuation date | `Duration_in_Months` | derived field |
| Instalment `AP x modal factor / frequency`; months between instalments; instalments payable `PPT x frequency` | `Instalment`, `Gap_Months`, `Instalments_Payable` | derived field |
| Minimum death benefit multiple of AP for the policy's age band | `Min_DB_Multiple` | derived field |
| Variant: interim bonus switch; SSV basis (0, 1, 2); GSV bonus scale first completed year, start rate, rate at maturity | `V_interim_bonus`, `V_ssv_basis`, `V_gsv_bonus_first_year`, `V_gsv_bonus_start`, `V_gsv_bonus_end` | variant field |
| Regime: 105% of premiums; paid-up years; policyholder share 0.9; shareholder fraction 1/9; solvency factors; control level | `R_db_premium_pct`, `R_paid_up_years`, `R_policyholder_share`, `R_shareholder_fraction`, `R_rsm_reserve_factor`, `R_rsm_sar_factor`, `R_control_level` | regime field |
| Regime GSV anchors: last year read from the table (3), plateau rate (0.5) and its last year (7), final rate (0.9) | `R_gsv_table_years`, `R_gsv_plateau`, `R_gsv_plateau_last_year`, `R_gsv_final` | regime field |
| GSV premium scale for the early years, by policy year and regime | table `par_gsv_scales`, value `gsv_premium` | table |
| Terminal bonus scale by completed years (0 to 30) and variant, in force and paid-up | table `par_bonus_scales`, values `tb_in_force`, `tb_paid_up` | table |
| Mortality by age (1 to 115), the private basis's table and the demo's invented one | table `mortality_par`, value `qx` | table |
| Annual discontinuance by policy year with the ultimate as the last row | table `lapse_rates_par`, value `rate` | table |
| Commission by policy year (1, 2 to 3, 4 and later) | table `commissions_par`, value `rate` | table |
| Reversionary rates: reserving, declared (bonus mode 0), derived best estimate (mode 1), market consistent; bonus mode | params `rb_rate_reserving`, `rb_rate_declared`, `rb_rate_be_derived`, `rb_rate_mc`, `bonus_mode` | product parameter |
| Mortality: experience %, smoker loading, female setback (years), reserving margin | `experience_mortality_pct`, `smoker_mortality_loading`, `female_setback_years`, `prudent_margin_mortality` | product parameter |
| Lapse: paid-up surrender rate, cash proportion, reserving margin (signed) | `paid_up_surrender_rate`, `surrender_proportion`, `prudent_margin_lapse` | product parameter |
| Expenses: acquisition fixed and % of AP, maintenance a year, claim, inflation, reserving margins on level and inflation | `acquisition_expense_fixed`, `acquisition_expense_pct_ap`, `maintenance_expense_pa`, `claim_expense`, `expense_inflation`, `prudent_margin_expense`, `prudent_margin_inflation` | product parameter |
| Valuation rate (annual); comparator SSV rate; tax rate; hurdle rate | `valuation_rate`, `ssv_comparator_rate`, `tax_rate`, `hurdle_rate` | product parameter |
| Equity weight of the par fund (from `par_fund_mix`) | `par_equity_weight` | product parameter (derived by P1) |
| Best-estimate discount rate, monthly (expected return, moved by the interest shock) | curve `be_discount_rate` | curve |
| Central path fund return, monthly, net of investment expense | curve `par_central_return` | curve |
| Selected path fund return; expense inflation addition; risk-free monthly forward | `par_fund_return`, `expense_inflation_add`, `reference_forward` | scenario variable |
| Stress run parameters (existing case shocks) | `mortality_mult`, `mortality_add`, `lapse_mult`, `expense_mult` (monthly), `inflation_add`, `equity_fall` (scalars) | run parameter |
| Clocks and flags from the P1 skeleton | see Task 1 | columns |

Further assumptions:

- A1. P1's validation rejects a record whose duration is at or beyond its term in months
  (a contract at its term on the valuation date has matured). The kernel never projects a
  maturity at step 0. If P1 accepts it, add the rule and its test in Task 1.
- A2. `reference_forward` reproduces the workbook's risk-free forwards: spot interpolated
  linearly in years, `v(t) = (1 + spot(t/12))^(-t/12)`, forward `v(t-1)/v(t) - 1`, with the
  interest shock added to the spot. P1 owns the round-trip test (P30). If P1 instead
  exposes a curve, read that curve wherever this plan reads `reference_forward`.
- A3. `be_discount_rate[t]` is `(1 + expected return + interest shift)^(1/12) - 1`, the
  expected return being `sum(w x r) - investment expense` from `par_fund_mix`.
- A4. `par_central_return[t]` is `(1 + sum(w x r) - expense)^(1/12) - 1` at every month; it
  carries no scenario and no stress.
- A5. Opening lives are 1 per record (as UL). Every amount the workbook calls "in force" is
  per record; every amount it calls "per policy" is per policy in force.

## Decisions (made here; record any deviation in the log)

1. **Three bases, one set of formulas.** Every per-basis column is written once and
   compiled on `reserving`, `be` and `mc`. The basis selects the reversionary rate, the
   decrement margins and stresses, the discount rate and the fund return of the asset share.
2. **The asset share's three paths are the three bases.** `reserving` is the central path
   (the reserve floor and the reserving view), `be` the selected scenario path, `mc` the
   risk-free path. The workbook computes the central and market-consistent paths in a
   collapsed form (opening plus the start-of-month items, less one total cost spread over
   survivors, times one plus the after-tax return). That is the same arithmetic as the
   best-estimate ladder. The kernel uses the best-estimate rung order on all three bases;
   floating-point order differs from the collapsed form, and parity holds within the money
   tolerance. On every path the workbook takes from best estimate: the decrement rates, the
   active share, premium, commission, expenses (with stresses) and claim expense; the
   kernel reads them with `at_basis("be", ...)`, so they compile once. The death benefit,
   the guaranteed benefit (cost-of-capital base), the shareholder transfer and the maturity
   benefit are the basis's own on `be` and `mc`; on `reserving` they are overridden with
   `@on("reserving", ...)` to read `be` (the workbook's central path uses best-estimate
   benefits and transfer). Surrender values are the basis's own (they read the basis's
   claim-point asset share).
3. **mc reads be.** Decrement bindings on `mc` are identical to `be` (no margin, the same
   stress run parameters), so `mc` decrements equal `be` bit for bit; a test asserts it.
   The paid-up bonus stock on `mc` takes the converting policy's vested bonus from `be`
   (one `@on("mc", ...)` override), as the workbook's market-consistent cashflows use the
   best-estimate paid-up amounts.
4. **The GSV uses the best-estimate vested bonus on every basis** (design call 8):
   `at_basis("be", rb_vested)`.
5. **Step 0.** Step 0 is the valuation instant: no cashflow, no decrement, no vesting, no
   return. Rates, clocks, benefit levels and balances are defined at step 0 (the workbook
   evaluates them there and the reserve floors read them). Every flow column carries
   `(t > 0)` explicitly, because the in-projection flag is 1 at step 0 for an in-force
   policy.
6. **Guarded ratios.** Where the workbook writes `IF(den <= g, 0, num / den)`, the kernel
   writes `if_(den <= g, 0, num / max(den, g'))` with `g'` = `g` when `g > 0` and `1e-300`
   when `g = 0`: exact whenever the guard is not taken, and JIT-safe. The workbook's guards
   are `1e-9` for per-policy values and `0` for unit values and conditional rates.
7. **Modulo and integer parts.** Use `%` and `floor` from `avk.model.lang`. Never apply `%`
   to a quantity that can be negative unless its result is masked: `(pm - 1) % gap` appears
   only under `t > 0`.
8. **Paid-up stock at step 0** is `Paid_Up_Sum_Assured` and `Vested_Reversionary_Bonus` for a
   status 1 record, nil otherwise. The workbook writes the first as `SA x proportion`; P1
   validates that the input equals it.
9. **Not ported:** the workbook's closing-based per-paid-up-policy benefit columns (PaidUp
   K, L, M, N and their best-estimate twins) and the stock reconciliation column (PaidUp O,
   AH). The cashflows read the opening-based columns, which are ported; P16 is a test that
   recomputes the stock independently. The "OK/FAIL" columns of the workbook are tests,
   not columns.

## Global constraints

- Formula rules (UL P2a and P2b): one docstring and one `return` per column; `if_`, `prev`,
  `nxt`, `at_basis`, `clip`, `floor`, `min`, `max`; one owner per column; `@override` for a
  replacement; `@on(basis, overrides=...)` for a basis variant; JIT-safe divisions
  (decision 6). A strongly connected component may use `prev` or `nxt`, never both.
- New formula modules go into the import-linter formula contract and the mypy formula
  override in `pyproject.toml` (follow how `unit_linked` modules are listed).
- `avk.model` stays free of product knowledge. No per-policy Python loops.
- Every existing product's saved results stay byte-identical; no PARTICIPATING saved table
  exists yet and P2a adds none.
- Memory and runtime: one test suite at a time; focused selections while working; the full
  default suite once at the end; stop any background run you no longer need. Parity runs
  use small books (Task 9: at most 40 policies).
- Keep `docs/superpowers/plans/par-p2a-log.md` current: task, files, tests and counts,
  decisions, the P1 name mapping, next step.

## Review focus

1. Every column below exists on the bases stated, and its formula follows the order of
   operations written here.
2. The central path never moves with the scenario: changing `par_fund_return` leaves every
   `reserving` and `mc` column bit-identical (workbook hand test H1, at kernel level).
3. Decrements are exhaustive on every basis at every month; `mc` decrements equal `be`.
4. The asset share ladder reconciles every month (`as_recon` nil) and is nil at and after
   maturity.
5. Kernel-versus-oracle parity for every column in the tables below, on all three bases,
   every month, on the parity book.

---

## Column contract

Notation: `pm` is `policy_month(t)`, `SA` is `self.policy.Sum_Assured`, `IF` is
`in_force_end`. "Bases: all" means compiled per basis; "inv" means basis-invariant (it reads
only invariant inputs or reads another basis with `at_basis`). Workbook references are
`Sheet!column` in the private column maps (BRF is BonusRollForward); "R / BE / MC" name the
workbook's three blocks. Each column's docstring is one sentence in your own words. Columns
are listed by module; a column that reads a later module (for example `pup_sv_payable`,
which reads the GSV scales and the ladder) is implemented in the task that adds what it
reads (here Task 6).

### Task 1 module: clocks and flags (`time.py`, P1's skeleton; inv)

P1's skeleton already exposes the clocks. Keep P1's columns; add any missing one with the
formula below.

| Column | Formula (AVK) | Workbook | Pinned by |
|---|---|---|---|
| `policy_month` | `self.policy.Duration_in_Months + t` | BRF!B | hand cases |
| `policy_year` | `if_(pm <= 0, 0, floor((pm - 1) / 12) + 1)` | BRF!C | hand cases |
| `completed_years` | `floor(pm / 12)` | BRF!D | hand cases |
| `age` | `Age_at_Policy_Start + max(0, floor((pm - 1) / 12))` | BRF!E | hand cases |
| `term_months` | `Policy_Term * 12` | — | — |
| `ppt_months` | `Premium_Payment_Term * 12` | — | — |
| `paid_up_status` | `self.policy.Policy_Status == 1` | — | — |
| `in_projection` | `pm > 0 and pm <= term_months(t)` | BRF!F | hand cases |
| `premium_due` | `t > 0 and pm <= ppt_months(t) and (pm - 1) % Gap_Months == 0 and paid_up_status(t) == 0` | BRF!G | annual, half-yearly, quarterly, monthly cases |
| `bonus_vests` | `t > 0 and pm > 0 and pm % 12 == 0 and pm <= term_months(t) and paid_up_status(t) == 0` | BRF!H | hand cases |
| `maturity` | `pm == term_months(t)` | BRF!I | hand cases |
| `instalments_paid` | `if_(paid_up_status(t), Premiums_Paid_To_Date / Instalment, min(Instalments_Payable, max(0, floor((pm - 1) / Gap_Months) + (pm > 0))))` | BRF!J | in force, limited pay after its term, paid-up |
| `premiums_paid` | `instalments_paid(t) * Instalment` | BRF!K | as above |
| `paid_up_proportion` | `min(1, instalments_paid(t) / Instalments_Payable)` | BRF!L | as above |
| `paid_up_sum_assured` | `SA * paid_up_proportion(t)` | BRF!M | as above |

### Task 2 module: bonus roll-forward (`bonus.py`; bases: all)

Bindings: `rb_rate_declared = by_basis(reserving=param("rb_rate_reserving"),
be=param("rb_rate_declared"), mc=param("rb_rate_mc"))`, `rb_rate_derived =
by_basis(reserving=param("rb_rate_reserving"), be=param("rb_rate_be_derived"),
mc=param("rb_rate_mc"))`, `bonus_mode = param("bonus_mode")`, `tb_scale =
table("par_bonus_scales", value="tb_in_force", axes=(int_axis("completed_years",
below="error", above="clamp"), keymap("Product_Variant", unknown="error", above="error")))`.

| Column | Formula (AVK) | Workbook R / BE / MC | Pinned by |
|---|---|---|---|
| `rb_rate_basis` | `if_(self.bonus_mode == 0, self.rb_rate_declared, self.rb_rate_derived)` | Control and Assumptions inputs | mode 0 and 1 on be; reserving and mc ignore the mode |
| `rb_rate` | `if_(t > 0 and pm <= term_months(t) and paid_up_status(t) == 0, rb_rate_basis(t), 0)` | N / AB / AP | oracle |
| `rb_open` | `prev(self.rb_vested, self.policy.Vested_Reversionary_Bonus)` | P / AD / AR | oracle |
| `rb_vesting` | `bonus_vests(t) * rb_rate(t) * (SA + rb_open(t))` | O / AC / AQ | oracle |
| `rb_vested` | `rb_open(t) + rb_vesting(t)` | Q / AE / AS | P2, P18, oracle |
| `interim_bonus` | `rb_rate(t) * (SA + rb_open(t)) * (max(pm - 1, 0) % 12) / 12 * self.policy.V_interim_bonus` | R / AF / AT | oracle; switch 0 gives nil |
| `tb_rate` | `self.tb_scale[completed_years(t), self.policy.Product_Variant]` | S / AG / AU | oracle |
| `terminal_bonus` | `tb_rate(t) * rb_vested(t)` | T / AH / AV | oracle |
| `sa_on_death` (inv) | `max(SA, Min_DB_Multiple * Annualised_Premium, R_db_premium_pct * premiums_paid(t))` | U / AI / AW | 105% and 7x cases |
| `death_benefit` | `sa_on_death(t) + rb_open(t) + interim_bonus(t) + tb_rate(t) * rb_open(t)` | V / AJ / AX | oracle |
| `maturity_benefit` | `maturity(t) * (SA + rb_vested(t) + terminal_bonus(t))` | W / AK / AY | oracle; nil off maturity |
| `guaranteed_benefit` | `SA + rb_vested(t)` | X / AL / AZ | oracle |
| `declarations` (inv) | `if_(t == 0 or paid_up_status(t), 0, max(0, min(floor(pm / 12), Policy_Term) - floor(Duration_in_Months / 12)))` | Y / AM / BA | hand cases |
| `rb_closed_form` | `(SA + Vested_Reversionary_Bonus) * (1 + rb_rate_basis(t)) ** declarations(t) - SA` | Z / AN / BB | P3, P18 |

t = 0: `rb_open(0)` is the prev default, the opening vested bonus; `rb_vesting(0)` is nil
(`bonus_vests` needs `t > 0`); `rb_vested(0)` equals the opening vested bonus. The
interim bonus reads the bonus brought forward, never this month's vesting.

### Task 3 module: decrements (`decrements.py`; bases: all)

Bindings: `mortality = table("mortality_par", value="qx", axes=(int_axis("age", below="clamp",
above="clamp"),))`; params as in the assumptions; `mort_margin = by_basis(reserving=
param("prudent_margin_mortality"), be=0.0, mc=0.0)`; `lapse_margin = by_basis(reserving=
param("prudent_margin_lapse"), be=0.0, mc=0.0)`; `stress_on = by_basis(reserving=0.0, be=1.0,
mc=1.0)`; `mortality_mult`, `mortality_add`, `lapse_mult` as `run_param(..., monthly=True)`;
`lapse = table("lapse_rates_par", value="rate", axes=(int_axis("policy_year", below="clamp",
above="clamp"),))`.

Rates (defined at every step, step 0 included):

| Column | Formula (AVK) | Workbook R / BE | Pinned by |
|---|---|---|---|
| `mortality_age` (inv) | `clip(age(t) - self.female_setback_years * (self.policy.Gender_Code == 1), 1, 115)` | inside C / U | female case |
| `q_base` (inv) | `self.mortality[mortality_age(t)] * self.experience_mortality_pct * if_(self.policy.Smoker_Code == 1, self.smoker_mortality_loading, 1) * self.policy.EMR` | RateTables!C | smoker and EMR case |
| `q_annual` | `min(0.999, q_base(t) * if_(self.stress_on, self.mortality_mult[t], 1 + self.mort_margin) + if_(completed_years(t) < self.policy.Flat_Extra_Term, self.policy.Flat_Extra / 1000, 0) + self.stress_on * self.mortality_add[t])` | C / U | oracle; flat extra ends on time; cat add first 12 months only (P4) |
| `q_monthly` | `1 - (1 - q_annual(t)) ** (1 / 12)` | D / V | oracle (decrement class) |
| `lapse_annual` | `self.lapse[policy_year(t)] * if_(self.stress_on, self.lapse_mult[t], 1 + self.lapse_margin)` | E / W | oracle; year 0 reads year 1 |
| `lapse_per_instalment` | `1 - (1 - min(lapse_annual(t), 0.99)) ** (self.policy.Gap_Months / 12)` | F / X | oracle |
| `pup_surrender_monthly` | `1 - (1 - min(self.paid_up_surrender_rate * if_(self.stress_on, self.lapse_mult[t], 1 + self.lapse_margin), 0.99)) ** (1 / 12)` | inside J, L / AB, AD | oracle |
| `before_paid_up_years` (inv) | `floor((pm - 1) / 12) < self.policy.R_paid_up_years` | inside I, J, K | boundary case |

Populations and exits (every exit carries `t > 0`; order inside a month: death on opening
lives, then discontinuance at a due date on the survivors of death, then the post-premium-term
monthly surrender, then maturity of everyone left):

| Column | Formula (AVK) | Workbook R / BE | Pinned by |
|---|---|---|---|
| `active_begin` | `prev(self.active_end, (Policy_Status == 0) + (Policy_Status == 2))` | O / AG at t-1 | oracle |
| `paid_up_begin` | `prev(self.paid_up_end, Policy_Status == 1)` | P / AH at t-1 | oracle |
| `deaths_active` | `active_begin(t) * q_monthly(t) * in_projection(t) * (t > 0)` | G / Y | oracle |
| `deaths_paid_up` | `paid_up_begin(t) * q_monthly(t) * in_projection(t) * (t > 0)` | H / Z | oracle |
| `discontinuing` | `(active_begin(t) - deaths_active(t)) * lapse_per_instalment(t) * premium_due(t)` | common factor of I, J, K | — |
| `lapses_nv` | `discontinuing(t) * before_paid_up_years(t)` | I / AA | oracle; nil from the paid-up year |
| `surrenders_active` | `discontinuing(t) * if_(before_paid_up_years(t), 0, self.surrender_proportion) + if_(pm > ppt_months(t) and in_projection(t) and t > 0, (active_begin(t) - deaths_active(t)) * pup_surrender_monthly(t), 0)` | J / AB | oracle; limited pay after its term |
| `conversions` | `discontinuing(t) * if_(before_paid_up_years(t), 0, 1 - self.surrender_proportion)` | K / AC | oracle |
| `surrenders_paid_up` | `(paid_up_begin(t) - deaths_paid_up(t)) * pup_surrender_monthly(t) * in_projection(t) * (t > 0)` | L / AD | oracle |
| `maturities_active` | `maturity(t) * (t > 0) * ((active_begin(t) - deaths_active(t)) - surrenders_active(t) - conversions(t) - lapses_nv(t))` | M / AE | oracle |
| `maturities_paid_up` | `maturity(t) * (t > 0) * ((paid_up_begin(t) - deaths_paid_up(t)) - surrenders_paid_up(t) + conversions(t))` | N / AF | oracle |
| `active_end` | `((active_begin(t) - deaths_active(t)) - surrenders_active(t) - conversions(t) - lapses_nv(t)) - maturities_active(t)` | O / AG | oracle |
| `paid_up_end` | `((paid_up_begin(t) - deaths_paid_up(t)) - surrenders_paid_up(t) + conversions(t)) - maturities_paid_up(t)` | P / AH | oracle |
| `in_force_end` | `active_end(t) + paid_up_end(t)` | Q / AI | oracle; U1 nil after the term |
| `exits` | `deaths_active(t) + deaths_paid_up(t) + surrenders_active(t) + surrenders_paid_up(t) + lapses_nv(t) + maturities_active(t) + maturities_paid_up(t)` | — | — |
| `exits_cumulative` | `prev(self.exits_cumulative, 0) + exits(t)` | inside T / AL | — |
| `decrement_identity` | `exits_cumulative(t) + active_end(t) + paid_up_end(t)` | T / AL | P1: equals 1 within 1e-9 relative, every basis, every month |
| `active_share` | `if_(prev(self.in_force_end, 0) <= 0, 0, prev(self.active_end, 0) / max(prev(self.in_force_end, 0), 1e-300))` | AssetShare share of active lives | oracle |

The workbook's reserving block has no catastrophe addition and no stress; `stress_on`
reproduces that. A conversion is a transfer, never an exit.

### Task 3 module: paid-up stock (`paid_up.py`; bases: all)

Bindings: `tb_scale_paid_up = table("par_bonus_scales", value="tb_paid_up", axes=(...as
tb_scale...))`.

| Column | Formula (AVK) | Workbook R / BE | Pinned by |
|---|---|---|---|
| `pup_entry_bonus` | `rb_vested(t)` | inside Decrements S / AK | oracle |
| `pup_entry_bonus_mc` | `@on("mc", overrides="pup_entry_bonus")`: `at_basis("be", self.rb_vested)(t)` | CashflowsMC reads PaidUp BE | mc equals be stock (test) |
| `pup_sa_stock` | `if_(t == 0, paid_up_status(t) * self.policy.Paid_Up_Sum_Assured, if_(maturity(t), 0, prev(self.pup_sa_stock, 0) * (1 - q_monthly(t) * in_projection(t)) * (1 - pup_surrender_monthly(t) * in_projection(t)) + conversions(t) * SA * paid_up_proportion(t)))` | Decrements R / AJ | P16 (test recomputes), oracle |
| `pup_rb_stock` | `if_(t == 0, paid_up_status(t) * self.policy.Vested_Reversionary_Bonus, if_(maturity(t), 0, prev(self.pup_rb_stock, 0) * (1 - q_monthly(t) * in_projection(t)) * (1 - pup_surrender_monthly(t) * in_projection(t)) + conversions(t) * pup_entry_bonus(t)))` | Decrements S / AK | P16, oracle |
| `pup_sa_pp` | `if_(paid_up_end(t) <= 1e-9, 0, pup_sa_stock(t) / max(paid_up_end(t), 1e-9))` | PaidUp H / AA | oracle |
| `pup_rb_pp` | `if_(paid_up_end(t) <= 1e-9, 0, pup_rb_stock(t) / max(paid_up_end(t), 1e-9))` | PaidUp I / AB | oracle |
| `pup_tb_rate` | `self.tb_scale_paid_up[completed_years(t), self.policy.Product_Variant]` | PaidUp J / AC | oracle |
| `pup_sa_open` | `prev(self.pup_sa_pp, 0)` | PaidUp P / AI | oracle (t >= 1) |
| `pup_rb_open` | `prev(self.pup_rb_pp, 0)` | PaidUp Q / AJ | oracle (t >= 1) |
| `pup_premiums_open` | `if_(SA == 0, 0, pup_sa_open(t) / max(SA, 1e-300)) * self.policy.Instalments_Payable * self.policy.Instalment` | PaidUp R / AK | oracle |
| `pup_death_payable` | `if_(pup_sa_open(t) <= 0, 0, max(pup_sa_open(t), R_db_premium_pct * pup_premiums_open(t)) + pup_rb_open(t) * (1 + pup_tb_rate(t)))` | PaidUp S / AL | oracle |
| `pup_maturity_payable` | `if_(pup_sa_open(t) <= 0, 0, pup_sa_open(t) + pup_rb_open(t) * (1 + pup_tb_rate(t)))` | PaidUp T / AM | oracle |
| `pup_sv_payable` | `max(gsv_premium_scale(t) * pup_premiums_open(t) + gsv_bonus_scale(t) * pup_rb_open(t), as_claim(t) * if_(SA == 0, 0, pup_sa_open(t) / max(SA, 1e-300)))` | PaidUp U / AN; CashflowsMC P (inline) | oracle on all three bases |

The stock rolls with the survival of opening paid-up lives and adds each month's
conversions at the converting policy's paid-up proportion and vested bonus after this
month's vesting. At maturity it is nil. `pup_sv_payable` reads the claim-point asset share
of its own basis: the central path on `reserving`, the selected path on `be`, the
risk-free path on `mc` (workbook PaidUp U, AN and CashflowsMC P).

### Task 4 module: unit guarantee and bonus cost (`guarantee.py`; bases: all)

Bindings: `be_discount_rate = curve("be_discount_rate", below="clamp", above="clamp")`,
`valuation_rate = param("valuation_rate")`, `reference_forward = scen("reference_forward")`.

| Column | Formula (AVK) | Workbook R / BE / MC | Pinned by |
|---|---|---|---|
| `disc_rate` | base (be): `self.be_discount_rate[t]` | YieldCurves F | oracle |
| `disc_rate_reserving` | `@on("reserving", overrides="disc_rate")`: `(1 + self.valuation_rate) ** (1 / 12) - 1` | YieldCurves H | oracle |
| `disc_rate_mc` | `@on("mc", overrides="disc_rate")`: `self.reference_forward[t]` | YieldCurves E | oracle |
| `discount_factor` | `prev(self.discount_factor, 1.0) / (1 + disc_rate(t) * (t > 0))` | YieldCurves I / G / D | summation tests (P15, P20 in P2b) |
| `unit_pv_flow` | `deaths_active(t) + deaths_paid_up(t) + maturities_active(t) + maturities_paid_up(t) + (surrenders_active(t) + surrenders_paid_up(t)) * gsv_bonus_scale(t)` | numerator of AssetShare E / F / G | — |
| `unit_pv` | `if_(pm >= term_months(t), 1, if_(in_force_end(t) <= 0, 0, (nxt(self.unit_pv_flow, 0) / max(in_force_end(t), 1e-300) + nxt(self.in_force_end, 0) / max(in_force_end(t), 1e-300) * nxt(self.unit_pv, 0)) / (1 + nxt(self.disc_rate, 0))))` | AssetShare E / F / G | oracle; equals an independent summation (test) |
| `bonus_cost_pp` | `rb_vesting(t) * unit_pv(t)` | BonusCost F / L / R | oracle |
| `sh_transfer_pp` | `bonus_cost_pp(t) * self.policy.R_shareholder_fraction` | BonusCost G / M / S | P17: equals cost / 9 within 1e-12 relative |
| `fund_cost_pp` | `bonus_cost_pp(t) / self.policy.R_policyholder_share` | BonusCost H / N / T | oracle |
| `ten_pct_transfer` | `bonus_cost_pp(t) * 0.1` | BonusCost V (be) | oracle on be |
| `ten_pct_gap` | `sh_transfer_pp(t) - ten_pct_transfer(t)` | BonusCost W (be) | equals cost / 90 (P6 diagnostic) |

`unit_pv` is a backward recursion: the value at the end of month t, per policy in force at
the end of t, of one unit of guaranteed benefit paid on the exits of later months (deaths
and maturities pay the unit; surrenders pay the GSV bonus scale), discounted at the
basis's rate. It is 1 from the maturity month on. `disc_rate` at step 0 is never read by a
recursion; `discount_factor(0)` is 1.

### Task 5 module: surrender values (`surrender.py`)

Bindings: `gsv_table = table("par_gsv_scales", value="gsv_premium",
axes=(int_axis("policy_year", below="clamp", above="clamp"), keymap("Regime", unknown="error",
above="error")))` (P1's key), `ssv_comparator_rate = param("ssv_comparator_rate")`.

| Column | Bases | Formula (AVK) | Workbook | Pinned by |
|---|---|---|---|---|
| `gsv_premium_scale` | inv | `if_(py <= 1, 0, if_(py <= R_gsv_table_years, self.gsv_table[py, Regime], if_(py <= R_gsv_plateau_last_year, R_gsv_plateau, if_(py >= Policy_Term - 1, R_gsv_final, R_gsv_plateau + (R_gsv_final - R_gsv_plateau) * (py - R_gsv_plateau_last_year) / max(Policy_Term - R_gsv_plateau_last_year - 2, 1)))))` with `py = policy_year(t)` | SurrenderValues G | hand table for terms 10, 12, 15, 20, 30 (rate class) |
| `gsv_bonus_scale` | inv | `if_(cy < V_gsv_bonus_first_year, 0, if_(cy >= Policy_Term, V_gsv_bonus_end, V_gsv_bonus_start + (V_gsv_bonus_end - V_gsv_bonus_start) * (cy - V_gsv_bonus_first_year) / max(Policy_Term - V_gsv_bonus_first_year, 1)))` with `cy = completed_years(t)` | SurrenderValues H | hand table |
| `gsv_pp` | inv | `gsv_premium_scale(t) * premiums_paid(t) + gsv_bonus_scale(t) * at_basis("be", self.rb_vested)(t)` | AssetShare T | oracle |
| `unit_pup_pv` | inv | `if_(pm >= term_months(t), 1, (nxt(self.q_monthly_be, 0) + (1 - nxt(self.q_monthly_be, 0)) * nxt(self.unit_pup_pv, 0)) / (1 + self.ssv_comparator_rate) ** (1 / 12))` | AssetShare C | oracle; summation test |
| `q_monthly_be` | inv | `at_basis("be", self.q_monthly)(t)` | Decrements V | — |
| `ssv_comparator` | inv | `(paid_up_sum_assured(t) + at_basis("be", self.rb_vested)(t)) * unit_pup_pv(t)` | AssetShare D; SurrenderValues K | oracle |
| `paid_up_benefit_pp` | inv | `paid_up_sum_assured(t) + at_basis("be", self.rb_vested)(t)` | SurrenderValues F | oracle |
| `ssv_pp` | all | `if_(V_ssv_basis == 0, as_claim(t), if_(V_ssv_basis == 1, ssv_comparator(t), max(as_claim(t), ssv_comparator(t))))` | AssetShare U (be); inside BD (reserving), BI (mc) | switch tests 0, 1, 2 |
| `sv_pp` | all | `max(gsv_pp(t), ssv_pp(t))` | AssetShare V / BD / BI | oracle |
| `sv_binding` | all | `if_(in_projection(t) == 0, 0, if_(gsv_pp(t) > ssv_pp(t) + 0.005, 1, 2))` (0 n/a, 1 guaranteed, 2 special) | SurrenderValues N | oracle (be) |
| `ssv_below_paid_up_pv` | all | `if_(in_projection(t) == 0 or V_ssv_basis == 0, 0, sv_pp(t) < ssv_comparator(t) - 0.005)` | SurrenderValues O | P12 (reported, not failed) |
| `ssv_first_special_step` | all | `if_(sv_binding(t) == 2, t, nxt(self.ssv_first_special_step, 0))` | SurrenderValues C370 (be, step 0) | hand case; 0 when never special |

The GSV premium scale reproduces the workbook's shape with its anchors as data: nil in
year 1, the table for years 2 to 3, the plateau to year 7, linear grading to the
third-last year, the final rate in the last two years. Note the workbook writes the
grading slope as `0.4 / max(term - 9, 1)`; with the demo anchors (0.5, 7, 0.9) the formula
above is that expression. Known workbook difference: at step 0 the workbook's
market-consistent surrender value ignores the SSV switch; the kernel applies it (only
`V_ssv_basis != 0` is affected; record it, and exclude that single cell from mc parity only
when the switch is not 0).

### Task 6 module: asset share ladder (`asset_share.py`)

Bindings: `fund_return_base = by_basis(reserving=curve("par_central_return",
below="clamp", above="clamp"), be=scen("par_fund_return"), mc=scen("reference_forward"))`,
`equity_shock_on = by_basis(reserving=1.0, be=1.0, mc=0.0)`, `equity_fall =
run_param("equity_fall")`, `par_equity_weight = param("par_equity_weight")`, `commission =
table("commissions_par", value="rate", axes=(int_axis("policy_year", below="clamp",
above="clamp"),))`, expense parameters, `expense_mult = run_param("expense_mult",
monthly=True)`, `inflation_add = run_param("inflation_add")`, `expense_inflation_add =
scen("expense_inflation_add")`, `tax_rate`, `hurdle_rate`.

Best-estimate inputs (inv; the asset share is held per policy in force, decrements applied
outside it):

| Column | Formula (AVK) | Workbook | Pinned by |
|---|---|---|---|
| `fund_return` (all) | `self.fund_return_base[t] - (t == 1) * self.equity_shock_on * self.equity_fall * self.par_equity_weight` | Scenarios J (be), K (reserving); YieldCurves E (mc) | oracle; equity case |
| `as_inflation` | `(1 + self.expense_inflation + self.inflation_add + self.expense_inflation_add[t]) ** (t / 12)` | factor in N, O, AI | oracle |
| `as_active_share` | `at_basis("be", self.active_share)(t)` | AG(t-1)/AI(t-1) | — |
| `as_premium` | `premium_due(t) * self.policy.Instalment * as_active_share(t)` | AssetShare L | oracle |
| `as_commission` | `as_premium(t) * self.commission[policy_year(t)]` | M | oracle |
| `as_acquisition` | `(t > 0) * (pm == 1) * (self.acquisition_expense_fixed + self.acquisition_expense_pct_ap * self.policy.Annualised_Premium) * self.expense_mult[t] * as_inflation(t)` | N | new-business case |
| `as_maintenance` | `(t > 0) * in_projection(t) * self.maintenance_expense_pa / 12 * self.expense_mult[t] * as_inflation(t)` | O | oracle |
| `as_q_death` | `if_(prev(at_basis("be", self.in_force_end), 0) <= 0, 0, (at_basis("be", self.deaths_active)(t) + at_basis("be", self.deaths_paid_up)(t)) / max(prev(at_basis("be", self.in_force_end), 0), 1e-300))` | W | oracle |
| `as_q_surrender` | same pattern on `surrenders_active + surrenders_paid_up` | X | oracle |
| `as_q_lapse` | same pattern on `lapses_nv` | Y | oracle |
| `as_q_maturity` | same pattern on `maturities_active + maturities_paid_up` | Z | oracle |
| `as_spread` | `if_(1 - as_q_death(t) - as_q_surrender(t) - as_q_lapse(t) - as_q_maturity(t) <= 0, 0, 1 / max(1 - as_q_death(t) - as_q_surrender(t) - as_q_lapse(t) - as_q_maturity(t), 1e-300))` | AQ | oracle; 1 at step 0, nil at maturity |
| `as_claim_expense` | `(as_q_death(t) + as_q_surrender(t)) * self.claim_expense * self.expense_mult[t] * as_inflation(t)` | AI | oracle (maturities carry no claim expense in the asset share) |

Basis-specific inputs (bases: all; reserving reads be through `@on`):

| Column | Formula (AVK) | `@on("reserving", ...)` | Workbook | Pinned by |
|---|---|---|---|---|
| `as_death_benefit` | `death_benefit(t)` | `at_basis("be", self.death_benefit)(t)` | AJ in AA / BE / BJ | oracle |
| `as_guarantee` | `guaranteed_benefit(t)` | `at_basis("be", self.guaranteed_benefit)(t)` | AL / AZ in AJ / BE / BJ | oracle |
| `as_maturity_benefit` | `maturity_benefit(t)` | `at_basis("be", self.maturity_benefit)(t)` | AK in AY, AZ | oracle on be |
| `as_bonus_cost` | `rb_vesting(t) * unit_pv(t) * as_active_share(t)` | `at_basis("be", self.as_bonus_cost)(t)` | H / inside BJ | oracle |
| `as_sh_transfer` | `as_bonus_cost(t) * self.policy.R_shareholder_fraction` | — (follows `as_bonus_cost`) | I / inside BJ | oracle; P6 at contract level |
| `as_fund_cost` | `as_bonus_cost(t) / self.policy.R_policyholder_share` | — | J | oracle |

The ladder (bases: all; t = 0 rows equal the opening asset share; every cost is spread over
the month's survivors):

| Column | Formula (AVK) | Workbook BE (reserving, mc) | Pinned by |
|---|---|---|---|
| `as_open` | `prev(self.as_close, self.policy.Opening_Asset_Share)` | K (BB, BG) | oracle |
| `as_after_premium` | `as_open(t) + as_premium(t)` | P | oracle |
| `as_after_commission` | `as_after_premium(t) - as_commission(t)` | Q | oracle |
| `as_after_acquisition` | `as_after_commission(t) - as_acquisition(t)` | R | oracle |
| `as_claim` | `as_after_acquisition(t) - as_maintenance(t)` | S (BC, BH): the measurement point | oracle |
| `as_death_paid` | `as_q_death(t) * as_death_benefit(t)` | AA | oracle |
| `as_released_death` | `as_q_death(t) * as_claim(t)` | AB | oracle |
| `as_cost_death` | `as_death_paid(t) - as_released_death(t)` | AC | oracle |
| `as_surrender_paid` | `as_q_surrender(t) * sv_pp(t)` | AD | oracle |
| `as_released_surrender` | `as_q_surrender(t) * as_claim(t)` | AE | oracle |
| `as_cost_surrender` | `as_surrender_paid(t) - as_released_surrender(t)` | AF | oracle |
| `as_released_lapse` | `as_q_lapse(t) * as_claim(t)` | AG | oracle |
| `as_cost_lapse` | `-as_released_lapse(t)` | AH | oracle; negative (credited to survivors, call 6) |
| `as_capital_proxy` | `(t > 0) * self.policy.R_control_level * (self.policy.R_rsm_reserve_factor * max(as_claim(t), 0) + self.policy.R_rsm_sar_factor * max(0, as_guarantee(t) - as_claim(t)))` | AJ | oracle |
| `as_cost_of_capital` | `self.hurdle_rate / 12 * as_capital_proxy(t)` | AK | oracle |
| `as_after_death` | `as_claim(t) - as_cost_death(t) * as_spread(t)` | AL | oracle |
| `as_after_surrender` | `as_after_death(t) - as_cost_surrender(t) * as_spread(t)` | AM | oracle |
| `as_after_lapse` | `as_after_surrender(t) - as_cost_lapse(t) * as_spread(t)` | AN | oracle |
| `as_after_claim_expense` | `as_after_lapse(t) - as_claim_expense(t) * as_spread(t)` | AO | oracle |
| `as_after_transfer` | `as_after_claim_expense(t) - as_sh_transfer(t) * as_spread(t)` | AP | oracle |
| `as_before_return` | `if_(maturity(t), 0, as_after_transfer(t) - as_cost_of_capital(t) * as_spread(t))` | AR | oracle |
| `as_investment_income` | `(t > 0) * as_before_return(t) * fund_return(t)` | AT | oracle |
| `as_tax` | `self.tax_rate * as_investment_income(t)` | AU | oracle |
| `as_after_return` | `as_before_return(t) + as_investment_income(t)` | AV | oracle |
| `as_close` | `if_(t == 0, as_open(t), if_(maturity(t) or in_projection(t) == 0, 0, as_after_return(t) - as_tax(t)))` | AW (BF, BK) | oracle on all three bases |
| `as_recon` | `if_(t == 0 or maturity(t) or in_projection(t) == 0, 0, as_open(t) + as_premium(t) - as_commission(t) - as_acquisition(t) - as_maintenance(t) - (as_cost_death(t) + as_cost_surrender(t) + as_cost_lapse(t) + as_claim_expense(t) + as_sh_transfer(t) + as_cost_of_capital(t)) * as_spread(t) + as_investment_income(t) - as_tax(t) - as_close(t))` | AX | nil within the money tolerance every month, every basis |
| `as_maturity_payment` | `maturity(t) * as_q_maturity(t) * as_maturity_benefit(t)` | AY | oracle on be |
| `as_cost_maturity` | `maturity(t) * as_q_maturity(t) * (as_maturity_benefit(t) - as_claim(t))` | AZ | oracle on be |
| `as_estate_absorbs` | `maturity(t) * ((as_cost_death(t) + as_cost_surrender(t) + as_cost_lapse(t) + as_claim_expense(t) + as_sh_transfer(t) + as_cost_of_capital(t)) + as_cost_maturity(t))` | BA | oracle on be |

Dependencies are acyclic within a month: `as_claim` does not read surrender values;
`sv_pp` reads `as_claim`; the cost rungs read `sv_pp`. The schedule is: decrements and
bonus forward; `unit_pv` and `unit_pup_pv` backward; the ladder forward. The ladder's
`prev(as_close)` makes it one forward component.

---

### Task 1: Bindings, P1 reconciliation, clocks

**Files:** `src/avk/products/participating/{bindings,features,preparation,validation,factory,time}.py`
(only where P1 lacks something), `pyproject.toml`; tests
`tests/participating/test_p2a_clocks.py`, `tests/participating/conftest.py`.

- [ ] Compare the assumption table above with P1's code. Write the name mapping in the
  log. Add missing fields, parameters and bindings in P1's style, each with a validation
  test (exact message) where it is input.
- [ ] In `conftest.py` add, following `tests/unit_linked/conftest.py`: `par_policy(number,
  variant, **fields)` building one valid `policies_par` row; a `par_projection` fixture
  that runs `check`, `lower` and `project(kernel, inputs, OutputRequest(diagnostics=True))`
  on a book and returns `grids[name@basis]` (falling back to the invariant `name`) for every
  policy and step; a `par_case(**overrides)` helper for one-policy books on the demo basis.
- [ ] Tests (hand-computed, one-policy books): new business annual pay (duration 0); in
  force at duration 18 months, quarterly; limited pay 10 of 20 years at duration 132;
  monthly mode at duration 7; paid-up (status 1) at duration 60; revived (status 2). Assert
  every clock column at steps 0, 1, the first due month, the first anniversary, the last
  premium month, the maturity month and one month after maturity. Include a test that a
  record at duration equal to its term is rejected (A1).
- [ ] Implement what is missing. Commit; log.

### Task 2: Bonus roll-forward

**Files:** `src/avk/products/participating/bonus.py`, `formulas.py` (compose); tests
`tests/participating/test_bonus.py`.

- [ ] Tests:
  - New business, term 20, rate r: `rb_vested` at maturity equals `SA ((1 + r)^20 - 1)`
    (P3) within the money tolerance on every basis with its own rate.
  - `rb_vested` equals `rb_closed_form` at every month on every basis for the six Task 1
    cases (P18), and never decreases (P2).
  - Interim bonus at policy month 18 equals `r (SA + vested) 5 / 12`; nil with
    `V_interim_bonus = 0`.
  - `sa_on_death`: a high-premium case where 105% of premiums paid binds from a stated
    month; a low-SA case where `Min_DB_Multiple x AP` binds; otherwise SA.
  - `maturity_benefit` is nil except in the maturity month.
  - Paid-up status: rate nil, vested constant at its input.
  - Bonus mode 1 changes only the `be` rate; `reserving` and `mc` columns are bit-identical
    between modes.
- [ ] Implement. Commit; log.

### Task 3: Decrements and the paid-up stock

**Files:** `decrements.py`, `paid_up.py`, `formulas.py`; tests
`tests/participating/test_decrements.py`, `tests/participating/test_paid_up.py`.

- [ ] Tests:
  - P1: `decrement_identity` equals 1 within 1e-9 relative at every step on every basis for
    every case, including a case with conversions, a limited-pay case past its premium term
    and a paid-up case.
  - `mc` decrement and population columns equal `be` bit for bit (`np.array_equal`).
  - Reserving margins move the rates in their stated direction (mortality up; lapse by the
    sign of the margin).
  - Before `R_paid_up_years` every discontinuance is a lapse without value; from that year
    the split is `surrender_proportion` to surrender and the rest to conversion.
  - After the premium term, active lives surrender monthly at the paid-up surrender rate
    and nothing is due.
  - Maturity sweeps everyone: `in_force_end` is nil at and after the maturity month (U1).
  - P16: recompute both paid-up stocks in numpy from the opening stock, the opening rates
    and the entrants (independent of the kernel formula) and compare every month, both
    bases, money tolerance.
  - `mc` paid-up stocks equal `be` bit for bit (decision 3).
  - The flat extra applies while completed years are below its term only; the female
    setback shifts the age; ages clamp at 1 and 115.
- [ ] Implement. Commit; log.

### Task 4: Unit guarantee, bonus cost, 90:10

**Files:** `guarantee.py`, `formulas.py`; tests `tests/participating/test_guarantee.py`.

- [ ] Tests:
  - `unit_pv` equals an independent numpy summation over later exits, per basis
    (`sum_{s>t} (deaths + maturities + surrenders x scale)(s) x v(s) / v(t) / IF(t)`), every
    month, money tolerance.
  - `unit_pv` is 1 from the maturity month; nil after the population is gone.
  - `discount_factor` reproduces `(1 + i)^(-t/12)` for the flat reserving rate (rate class).
  - P17: `sh_transfer_pp == bonus_cost_pp / 9` within 1e-12 relative at every month on all
    bases; `fund_cost_pp == bonus_cost_pp / 0.9`; `ten_pct_gap == bonus_cost_pp / 90`.
  - Raising the reserving rate leaves `be` and `mc` columns bit-identical.
- [ ] Implement. Commit; log.

### Task 5: Surrender values

**Files:** `surrender.py`, `formulas.py`; tests `tests/participating/test_surrender.py`.

- [ ] Tests:
  - `gsv_premium_scale` by policy year for terms 10, 12, 15, 20 and 30 against a hand
    table (rate class), including year 1 nil, the table years, the plateau, the grading and
    the last two years.
  - `gsv_bonus_scale` before its first year, on the line, and from the term.
  - `unit_pup_pv` equals the numpy survival-discounted value of 1 at maturity.
  - `ssv_pp` with `V_ssv_basis` 0, 1 and 2 on each basis; `sv_pp` is the greater of the two
    values; `sv_binding` codes; `ssv_first_special_step` on a case where the special value
    overtakes the guaranteed value (and 0 where it never does).
  - The GSV is identical on all three bases (it reads the be vested bonus).
  - `pup_sv_payable` on each basis reads that basis's claim-point asset share.
- [ ] Implement. Commit; log.

### Task 6: Asset share ladder

**Files:** `asset_share.py`, `formulas.py`; tests `tests/participating/test_asset_share.py`.

- [ ] Tests:
  - `as_recon` is nil within the money tolerance at every month on every basis for every
    case.
  - A hand case: zero mortality and lapse tables, zero expenses, zero commission, tax 0.2,
    flat return i. The closing asset share follows `(AS + P) (1 + i (1 - 0.2))` less the
    shareholder transfer and the cost of capital, computed by hand for 14 months across a
    vesting.
  - Changing `par_fund_return` (a different deterministic path) leaves every `reserving`
    and `mc` column bit-identical, and moves `be` (H1 at kernel level).
  - `equity_fall = 0.3` lowers `fund_return` at step 1 by `0.3 x par_equity_weight` on
    `reserving` and `be` only; `mc` is unchanged.
  - The asset share is nil at the maturity month and after; `as_cost_lapse <= 0`;
    `as_spread` is 1 at step 0 and nil at maturity; `as_estate_absorbs` is non-zero only
    at maturity.
  - The `reserving` ladder's death benefit, guarantee and transfer equal `be`'s
    (decision 2).
  - `as_close(0)` equals `Opening_Asset_Share` on every basis.
- [ ] Implement. Commit; log.

### Task 7: Oracle input adapter and name map

**Files:** `tests/participating/oracle_inputs.py`, `tests/participating/parity_map.py`.

#### The oracle contract (PO, `tests/participating/oracle.py`; read its docstring first)

The oracle is independent: it imports nothing from `avk`. Its public API:

- `oracle.project(policy: Policy, basis: Basis, options: RunOptions = DEFAULT_OPTIONS) -> Result`.
- `Policy` (frozen dataclass): `reference`, `entry_age`, `term_years`, `payment_years`,
  `premium_mode` (instalments a year), `annual_premium`, `sum_assured`, `duration` (months),
  `premiums_paid`, `opening_bonus`, `opening_asset_share`, `status` (`"active"`,
  `"paid_up"`, `"revived"`), `female`, `smoker`, `mortality_rating`, `flat_extra` (per
  mille), `flat_extra_years`, `count`, `instalments_paid`, `opening_paid_up_fraction`.
- `Basis` (frozen dataclass): sequences `mortality` (age 1 upwards), `terminal_rates` and
  `paid_up_terminal_rates` (completed year 0 upwards), `spot_curve` ((years, rate) pairs),
  `lapse_rates` (policy year 1 upwards) with `ultimate_lapse`, `commission_rates` (year 1,
  years 2 to 3, later), `gsv_premium_rates` (years 1 to 3), `fund_weights` and
  `asset_returns` (equity first), `stress_sizes` (nine, in the order mortality level,
  catastrophe, lapse up, lapse down, expense level, expense inflation, equity, interest up,
  interest down), `correlations`; scalars for every other assumption (`mortality_scale`,
  `female_setback`, `smoker_loading`, `mortality_margin`, `paid_up_lapse`,
  `cash_surrender_fraction`, `lapse_margin`, the expense, margin and inflation fields,
  `valuation_rate`, `tax_rate`, `hurdle_rate`, `risk_cost_rate`, `risk_unwind_rate`,
  `contingency_rate`, `comparator_rate`, `opening_estate`, `estate_reserve_fraction`,
  `declared_rate`, `reserving_bonus`, `be_bonus`, `mc_bonus`, the regulation fields
  `death_premium_multiple`, `death_paid_fraction`, `paid_up_years`, `policyholder_fraction`,
  `shareholder_multiple`, `reserve_capital_factor`, `risk_capital_factor`,
  `capital_multiple`, `modal_factors`, the GSV anchors `gsv_middle_rate`,
  `gsv_final_rate`, `gsv_bonus_start`, `gsv_bonus_end`, `gsv_bonus_first_year`,
  `investment_expense`, the scenario sizes and the eligibility limits). `expected_return`
  is a property. Its field defaults are illustrative: the adapter sets every field.
- `RunOptions`: `fund_returns` and `inflation_additions` (monthly paths from month 0,
  covering the horizon), `stress` (0 central, 1 to 9 as `stress_sizes`), `bonus_mode`,
  `surrender_basis` (the SSV switch), `estate_on`, `coverage_basis`, `payout_target`,
  `declared_rate_override`, `observation_months`, `fixed_stress_liabilities`,
  `fixed_tvog`.
- `oracle.scenario_options(basis, months, scenario, options)` builds path 1 to 8.
- `Result.monthly[sheet][column]` is a list indexed by projection month from 0. Sheets:
  `bonus`, `decrements`, `asset_share`, `paid_up`, `bonus_cost`, `surrender`,
  `cashflows_reserving`, `reserve`, `cashflows_be`, `cashflows_mc`, `par_fund`,
  `solvency`, `mcev`, `ifrs17`. Per-basis columns carry the prefixes `reserving_`, `be_`,
  `mc_`. The grid ends at the policy's maturity unless `observation_months` is larger:
  compare the kernel only on the months the oracle returns (0 to the remaining term), or
  pass a longer `observation_months` when a test needs months past maturity.
- Headline blocks: `Result.book`, `bonus`, `scenarios` (one row per path),
  `risk_capital`, `mcev`, `ifrs17`, `summary`; `oracle.group_inputs(results)` for IFRS 17
  groups.

The oracle's `asset_share` sheet holds the best-estimate ladder rung by rung (unprefixed:
`opening`, `premium`, ..., `closing`, `ladder_residual`, `maturity_paid`,
`maturity_cost`, `estate_absorption`) and the central and market-consistent paths in the
workbook's collapsed form (`central_opening`, `central_claim_point`,
`central_surrender`, `central_cost`, `central_closing`, and `mc_` likewise). Compare the
kernel's `reserving` and `mc` ladders on those five quantities (opening, claim point,
surrender value, the total cost `sum of the cost rungs`, closing); compare every rung on
`be`.

#### Steps

- [ ] `oracle_inputs.py`: `oracle_policy(row, valuation_date) -> oracle.Policy`,
  `oracle_basis(folder) -> oracle.Basis` (every field set from the demo basis files: no
  oracle default may survive; a test asserts it by comparing `dataclasses.fields` with the
  set the adapter writes), `oracle_options(scenarios, path_index, stress=0, **switches) ->
  oracle.RunOptions` taking `par_fund_return` and `expense_inflation_add` from the
  scenario set. The adapter reads files with polars (it may use `avk.inputs` readers),
  never kernel modules.
- [ ] `parity_map.py`: `MAP = {(avk_column, basis): (sheet, oracle_column, tolerance_class)}`
  for every column of this plan. Per-basis columns map to `be_x`, `reserving_x`, `mc_x`
  (for example `(rb_vested, "be") -> ("bonus", "be_vested", "value")`,
  `(active_end, "reserving") -> ("decrements", "reserving_active", "decrement")`,
  `(unit_pv, "mc") -> ("asset_share", "mc_guarantee_unit", "value")`,
  `(as_claim, "reserving") -> ("asset_share", "central_claim_point", "value")`,
  `(sv_pp, "be") -> ("asset_share", "surrender_value", "value")`,
  `(gsv_premium_scale, None) -> ("surrender", "gsv_premium_scale", "rate")`). mc
  decrements map to the oracle's `be_` columns (decision 3). Unmapped kernel columns are
  listed with the reason (an identity, a kernel helper, a column the oracle collapses).
- [ ] A test that every column of the contract is mapped or listed with a reason.
- [ ] If the oracle lacks a quantity, extend the oracle from this plan and the design, never
  from the kernel code, keep its independence, and record it in the log.

### Task 8: Kernel-versus-oracle parity

**Files:** `tests/participating/test_kernel_parity_p2a.py`.

- [ ] Parity book (at most 40 policies): the demo generator's mechanisms (design 5.18) plus
  the six Task 1 cases. Run the kernel once (diagnostics grids) and `oracle.project` once
  per policy with `oracle_options` for the same path. For every mapped column, compare per
  policy and month over the oracle's months with `parity_check` (copy the UL helper into the
  PAR conftest) and the mapped class. Never relax a tolerance; a mismatch is a defect on
  one side: find it, fix it, log it.
- [ ] Repeat on `oracle.scenario_options` paths 3 (equity down) and 4 (crash), built for the
  oracle and, for the kernel, as a two-path scenario file with the same monthly values; and
  with stress 7 (equity) against `equity_fall` set to the basis's equity stress size.
- [ ] Record each column's largest relative difference in the log.

### Task 9: Invariance, JIT guard, checks

**Files:** `tests/participating/test_p2a_invariance.py`, `docs/products/participating.md`
(engine section: clocks, bonus, decrements, paid-up stock, asset share, unit guarantee,
surrender values, the three paths), `CHANGELOG.md`.

- [ ] Batch and thread invariance: the parity book at batch sizes 1, 7 and 40 and with 1 and
  4 threads gives bit-identical grids.
- [ ] `NUMBA_DISABLE_JIT=1 uv run pytest tests/participating/test_asset_share.py
  tests/participating/test_guarantee.py` passes (guarded divisions are safe).
- [ ] Record the compile time of the PARTICIPATING kernel and the column count.
- [ ] Run every check in `CLAUDE.md` (except `uv sync`). Paste the summary into the log.
  Every existing saved table is byte-identical (`git diff --stat -- tests/saved` is empty).
- [ ] Final report in the log.

## Done when

Every task's tests pass and every CLAUDE.md check passes. Every column of the contract
agrees with the oracle on the parity book within the CLAUDE.md tolerances on all three
bases. Checks P1, P2, P3, P6 (contract level), P12, P16, P17 and P18 are tests. No saved
table changed. `par-p2a-log.md` records the P1 name mapping, decisions, parity maxima, the
compile time and open points for P2b.

## Questions for the maintainer (default the orchestrator takes)

1. The workbook's high-inflation path changes only the fund return; the live expense
   formulas have no link to the scenario selector, so its expense inflation addition is
   not applied (PO log, confirmed). The live formulas are the reference: the kernel reads
   `expense_inflation_add` from the scenario (design 5.4), and the workbook reproduction
   (private recon, oracle parity) sets that variable to 0 on path 8. Default: keep the
   design's variable; parity runs with the oracle's `inflation_additions` equal to the
   kernel's path.
2. The central and market-consistent paths take decrements, expenses (with stresses) and
   claim expense from best estimate, and the central path takes the best-estimate death
   benefit, guarantee and transfer (workbook). Default: keep.
3. At step 0 the workbook's market-consistent surrender value ignores the SSV switch.
   Default: apply the switch at every step (only non-default switches are affected).
4. A record at its term on the valuation date: default reject in validation (A1).
