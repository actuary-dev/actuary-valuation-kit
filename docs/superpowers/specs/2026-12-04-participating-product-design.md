# Participating product (PARTICIPATING): design

Status: orchestrator design, 2026-12-04 · Tracker:
[participating status](../plans/2026-12-04-participating-status.md) · Prompts:
[phase prompts](../plans/2026-12-04-participating-phase-prompts.md)

Source material (outside the public repository, read-only, never copied or quoted into it):
`C:\avkwt\_ref\par\PAR_Product_Specification.md`, `C:\avkwt\_ref\par\PAR_Model_Specification.md`
and the maintainer's workbook
`C:\avkwt\_ref\par\India_IRDAI_ParEndowment_GPV_AssetShareBonus_v2_1.xlsx` (35 sheets, a
single-policy engine with 20 demonstration policies). Readable extracts:
`C:\avkwt\_ref\par\dump\<Sheet>.txt` (every cell, value and formula) and
`C:\avkwt\_ref\par\dump\colmap_<Sheet>.txt` (one line per projection column: header, name
tag, formula at t = 1 and at t = 0). `C:\avkwt\_ref\xlsx_dumpf.py` and
`C:\avkwt\_ref\xlsx_colmap.py` regenerate them.

Precedence: the product specification governs the contract; the model specification and the
workbook govern the arithmetic. Where the model specification and the workbook differ, the
workbook (version 2.1, the maintainer's later build) governs, and the difference is a switch
where the workbook keeps one (section 9 lists the calls).

## 1. Intent

Add a participating (with-profits) savings product family to Actuary Valuation Kit. The
base is the regular or limited premium participating endowment of the source material:
compound reversionary bonus vesting annually, interim bonus on death, a non-guaranteed
terminal bonus scale, a retrospective asset share, guaranteed and special surrender values,
reduced paid-up benefits that keep vested bonus, a gross premium valuation reserve with
floors, the 90:10 surplus distribution with its one-ninth shareholder transfer, and an
estate that absorbs the cost of guarantees and smoothing. It runs as a portfolio engine:
every policy is projected at once, so the single-policy limits of the workbook (one selected
policy, a stored book, a per-policy estate scaling) become portfolio results.

## 2. Goals, non-goals, anti-goals

Goals

- G1 Product code `PARTICIPATING` in `ProductRegistry.default()`; `avk check` and the
  Valuation run work on the deterministic path and on supplied multi-path scenario sets.
- G2 One policy table (`policies_par`, one row per policy) with contract, life, status,
  history (premiums paid, instalments paid, vested bonus, opening asset share) and IFRS 17
  grouping fields; validation of every eligibility rule before projection.
- G3 Contract scales as data that an experience assumption cannot move: declared bonus
  rates by declaration year, terminal bonus scales (in force and paid-up), guaranteed
  surrender value scales, bonus surrender value scale, modal factors, eligibility limits.
- G4 Prescribed constants keyed by regime (`IRDAI_2024`), each with its citation and
  verification status in the documentation.
- G5 Three bases, each with its own reversionary bonus rate: `reserving` (valuation rate,
  margins, valuation bonus rate), `be` (expected fund return, declared rate, reads the
  scenario), `mc` (risk-free curve, market-consistent bonus rate).
- G6 Every mechanism of the workbook, column for column: two clocks and flags, bonus
  roll-forward, decrements with lapse without value and paid-up conversion, the paid-up
  stock, the asset share ladder on three return paths, the present value of a unit of
  guarantee and the cost of a declaration, surrender values, cashflows, reserve and floors,
  par fund and estate, analysis of surplus, solvency, tax with loss carry-forward,
  contingency appropriation, profit signature, MCEV with its capital identity and second
  build, bonus supportability, IFRS 17 under the variable fee approach, stress capital.
- G7 The 8-path scenario set of the workbook as a supplied scenario library, with
  per-path cost of guarantee and smoothing, mean and worst case, and TVOG.
- G8 Bonus-rate calibration outside the kernel: a run-level solver that finds the rate at
  which the payout-to-asset-share ratio meets the target, on each basis, and a
  sensitivity grid that shows the crossing.
- G9 Invented demo book and basis, saved results, an independent scalar oracle, every
  workbook check as a test, user documentation.
- G10 Private reconciliation: on the workbook's own basis and 20 policies, the AVK
  results agree with the workbook's stored per-policy results and with its full monthly
  grid for the selected policy, within the CLAUDE.md tolerances.

Non-goals for the first delivery (phase P5, section 7)

Simple reversionary bonus, single premium, money-back survival benefits, whole life,
cash bonus option, riders, policy loans, revival as a projected decrement, a built-in
stochastic generator for the par fund (the UL multi-asset generator feeds it through the
conversion in 5.4), the IAI guidance on par surrender values beyond the simplified reading.

Anti-goals

- Any change to an existing product's saved results (they stay byte-identical).
- Relaxing any parity tolerance.
- Per-policy Python loops, hidden defaults, missing values turned into zero.
- `avk.model` learning about participating business; products importing runs or I/O.
- A bonus rate solved by iteration inside the kernel (the circularity is broken by making
  the rate an input and testing supportability; calibration is a separate run).
- Real policy or assumption data, the maintainer's documents or text from them in the
  repository.

## 3. Constraints

- Formula language as in UL: a column is a docstring and one `return` expression; `if_`,
  `prev`, `nxt`, `at_basis` only; float64, IEEE, no fastmath; blocks of 1024 policies.
- Inputs load explicitly and validate before projection; strict public formats.
- Import-linter contracts unchanged.
- Existing saved demo tables stay byte-identical; new PARTICIPATING saved tables need the
  orchestrator's review and a written explanation (the maintainer approved this practice
  for UL).
- The repository is public. The workbook's numeric assumptions may appear in the private
  reconciliation basis only; the public demo basis is invented (it may share round
  illustrative magnitudes such as a 4% bonus rate, never the workbook's tables).

## 4. Approaches considered

| Question | Options | Decision |
|---|---|---|
| Where the asset share lives | (a) per policy in force inside the kernel, decrements applied outside it (workbook); (b) per initial policy | **(a)**, as the workbook and the model specification require; costs are spread over the survivors of the month |
| Fund return input | (a) one scenario variable, the par fund's monthly net return; (b) four asset-class variables combined in the kernel | **(a)** `par_fund_return`. The workbook defines its eight paths directly as fund returns (the crash path is not expressible as annual asset rates), so (b) cannot reproduce it. The equity stress uses the equity weight from the fund mix. A documented conversion turns asset-class paths from the UL generator into fund-return paths. |
| The reserving basis and the scenario | read the scenario like BE; or a separate central path | **Separate central path**: a deterministic curve binding (not a scenario variable), so the reserve and the surrender value floor never move with the scenario, as the workbook does |
| The bonus-rate circularity | iterate in kernel; input rate plus supportability test; offline solve | **Input rate plus test in the kernel; solve as a separate run (G8)** |
| Estate | per-policy scaled amount (workbook); portfolio-level only | **Per-policy columns that sum to the portfolio estate.** Opening estate per policy is product data (flat amount per policy, the workbook's convention, plus an optional percentage of the policy's valuation-date reserve); checks P7 and P9 are asserted on the aggregate and reported per policy |
| Special surrender value | PV of paid-up benefits (model specification); asset share with the PV as comparator (workbook) | **Switch `ssv_basis`**: 0 asset share (default, workbook), 1 PV of paid-up benefits, 2 the greater of the two. Check P12 reports the shortfall against the PV |
| Paid-up policies | track each converting cohort; or keep running totals per policy | **Aggregate paid-up amounts per policy**, as the workbook (averaging is exact for the stock) |
| Product family | reuse `ProtectionProduct`; new family | **New `ParticipatingProduct` family** with ports (5.1) |

## 5. Design

### 5.1 Code layout

```
src/avk/products/participating/
  __init__.py
  bindings.py       codes, table names, status codes, regimes, field names
  features.py       variant and regime fields, meanings, allowed values (one source of truth)
  formulas.py       composition and the Participating product class
  time.py           two clocks and the flags
  bonus.py          reversionary, interim and terminal bonus, guaranteed benefit, per basis
  decrements.py     active and paid-up lives, five exits, two bases (mc reads be)
  paid_up.py        paid-up stock of sum assured and vested bonus
  asset_share.py    the ladder on the selected, central and market-consistent paths
  guarantee.py      present value of a unit of guarantee, cost of a declaration, 90:10
  surrender.py      GSV, SSV, which binds, PV of paid-up benefits
  cashflows.py      per-basis cashflows, timing split, liabilities
  reserves.py       gross premium valuation, floors, binding floor, roll-forward strain
  par_fund.py       fund assets, estate, surplus arising, analysis of surplus, distribution
  capital.py        solvency margin, capital, tax with loss carry-forward, profit signature
  mcev.py           PVFP, frictional cost, CRNHR, VIF, capital identity, second build
  supportability.py payout ratio, cost of guarantee and smoothing (per path)
  ifrs17.py         VFA ports and coverage units
  stress_sources.py StressCapital sources and stresses
  factory.py, preparation.py, validation.py, output_columns.py
docs/products/participating.md
examples/demo/basis/...           invented PARTICIPATING basis (from `avk demo generate`)
tests/participating/              oracle.py, test files, spec checks
```

`ParticipatingProduct(Product)` joins `avk.model.lang` with abstract ports
`premium_income`, `acquisition_cost`, `expense_outgo`, `benefit_outgo`,
`guaranteed_benefit`, `asset_share` and `coverage_units`. Module names are the intent;
builders may merge or split them.

### 5.2 Inputs

**`policies_par`**, one row per policy; every column explicit, none defaulted:

| Group | Columns |
|---|---|
| Keys | Policy Number, Product Code, Product Variant, Valuation Date (equals the run's) |
| Contract | Policy Start Date, Policy Term (Years), Premium Payment Term (Years), Premium Frequency (1, 2, 4, 12), Annualised Premium, Sum Assured, Distribution Channel, Currency |
| Life | Date of Birth, Age at Policy Start, Gender, Smoking Status, Underwriting Class, EMR, Flat Extra (per mille a year), Flat Extra Term (Years) |
| Status | Policy Status (0 in force: premium paying or fully paid under a limited term; 1 reduced paid-up; 2 revived, projected as in force), Status Date, Revival Date (status 2, else empty), Paid Up Sum Assured (status 1, else 0) |
| History | Premiums Paid To Date, Instalments Paid, Vested Reversionary Bonus, Opening Asset Share, Asset Share Scaling (1 unless the opening asset share was deliberately scaled; carried for audit) |
| IFRS 17 | Portfolio, Issue Cohort, Profitability Group, Transition Approach, Measurement Model (VFA), Legal Entity |

Duration in months is derived from the dates (as UL). The instalment is
`AP x modal factor / instalments per year`. Total premiums paid is an input and is the
base for the 105% floor, the GSV and the paid-up proportion; it must agree with
instalments paid x instalment (validation).

Validation (before projection, exact messages; an invalid record is rejected, not dropped
silently, and the error names the rule): entry age 18 to 55 last birthday; maturity age at
most 70; term 10 to 30; premium payment term equal to the term or one of the variant's
limited terms and strictly less than the term; sum assured at least the minimum; AP at
least the minimum for the mode; status rules (paid-up only after the regime's paid-up
years of premium, paid-up sum assured equal to `SA x instalments paid / instalments
payable` within tolerance); history amounts nonnegative; dates consistent. The variant's
limits are data. Demonstration policy 20 of the workbook (fails eligibility) becomes a
validation test.

**Product and regulation tables** (names are the intent; P1 fixes them):

- `par_variants` keyed by Product Variant: benefit form (endowment), limited premium
  terms allowed, eligibility limits, modal factors and gaps, interim bonus switch, terminal
  bonus first completed year, bonus surrender value start year and rates (start, at
  maturity), `ssv_basis`, `regime`.
- `par_bonus_scales` by completed policy year and variant: terminal bonus in force,
  terminal bonus paid-up.
- `par_gsv_scales` by policy year and regime: GSV percentage of premiums for the
  prescribed years; the grading between year 8 and the third-last year and the final two
  years are formulas of the term with the scale's anchor values as data.
- `par_declared_rates` by declaration year and variant: the historic declared rates (used
  by the demo generator to derive opening vested bonus and by a plausibility diagnostic).
- `par_regulation` keyed by regime: minimum death benefit multiple by age band, 105% of
  premiums paid, paid-up years, revival years, policyholder share 0.9, the shareholder
  fraction (one-ninth, held as its own value and checked against the share), solvency
  factors 4.0% and 0.3%, control level 150%, zero floor.
- `par_fund_mix`: asset class, weight, expected return, volatility; investment expense.
  The expected net fund return is `sum(w x r) - expense`; the equity weight is read by the
  equity stress and the scenario conversion.
- `par_bonus_rates` by basis (reserving, be, mc): the reversionary rate each basis
  projects, plus the payout target and the switches of 5.13.

**Experience and economic tables**: `mortality` (shared; experience percentage, female
setback, smoker loading, reserving margin in `product_parameters`), `lapse_rates_par`
(annual discontinuance by policy year with an ultimate rate; paid-up surrender rate;
proportion taking cash; signed reserving margin), `commissions_par` (by policy year band),
expenses (acquisition fixed and percentage of AP, maintenance per annum, claim expense,
inflation, pricing uplift, reserving margins), `interest_rates` (valuation rate, expected
return, risk-free spot or forward curve, IFRS 17 curve) and `product_parameters` column
`PARTICIPATING` (tax rate, hurdle rate, IFRS 17 cost-of-capital and unwind rates,
contingency appropriation, comparator SSV rate, opening estate per policy and percentage,
historic return for derived opening asset shares, stress sizes).

### 5.3 Bases and economics

| Basis | Discount | Fund return for the asset share | Bonus rate | Decrements | Scenario |
|---|---|---|---|---|---|
| `reserving` | valuation rate, flat monthly | central path (floor only) | valuation rate (`par_bonus_rates.reserving`) | reserving margins | never |
| `be` | expected return (monthly, with the interest stress) | `par_fund_return` (selected path) | declared rate (bonus mode 0) or the derived rate (mode 1) | best estimate | yes |
| `mc` | risk-free monthly forwards | risk-free forwards | market-consistent rate | best estimate | never |

The risk-free curve is one set of spot inputs interpolated linearly in years, with monthly
forwards `v(t-1)/v(t) - 1`, as the workbook. A round-trip check (spot reproduced from its
own discount factors at the input terms) is a test.

### 5.4 Scenario variables

`roi`, `vroi`, `reference_forward` as other products, plus `par_fund_return`, the
participating fund's monthly return net of investment expense. Deterministic runs derive
it from `par_fund_mix`: `(1 + sum(w x r) - expense)^(1/12) - 1`. The eight workbook paths
(central, equity up and down, crash with five-year recovery, low for long, rates up and
down, high inflation) are a scenario library written by `avk scenarios` in the supplied
Parquet format; the high-inflation path also carries the expense inflation addition, so
expense inflation is a scenario variable too (`expense_inflation_add`, zero centrally).
Conversion from asset-class paths: annualise each monthly asset return, weight, subtract
the expense, return to monthly. The central path the reserving basis reads is a curve
binding computed from the same table, never the scenario.

### 5.5 Two clocks and flags

Projection step `t` from the valuation date (step 0: no cashflow, no decrement); policy
month `m = duration + t`; policy year `ceil(m / 12)` (0 at m = 0); completed years
`floor(m / 12)`; attained age `entry age + max(0, floor((m - 1) / 12))`. Flags: in
projection (`0 < m <= term months`), premium due (`t > 0`, `m <= PPT months`,
`(m - 1) mod gap = 0`, not paid-up), bonus vests (`t > 0`, `m > 0`, `m mod 12 = 0`,
`m <= term months`, not paid-up), maturity (`m = term months`). Instalments paid,
total premiums paid, paid-up proportion and paid-up sum assured follow the workbook
(paid-up policies keep their inputs).

### 5.6 Bonus roll-forward (per basis)

Rate applies inside the term and not on paid-up policies. Vesting at the end of the policy
year on `SA + vested bonus brought forward`; vested bonus never decreases; interim bonus
`rate x (SA + brought forward) x completed months of the year / 12`; terminal rate from
the in-force scale by completed years (paid-up scale on the paid-up stock);
terminal bonus `rate x vested bonus`; sum assured on death
`max(SA, multiple(age band) x AP, 1.05 x premiums paid)`; death benefit
`SA on death + brought forward + interim + terminal rate x brought forward`; maturity
benefit `SA + vested + terminal` in the maturity month; guaranteed benefit `SA + vested`
(no terminal bonus). Declarations since valuation and the closed form
`(SA + RB0)(1 + r)^n - SA` are columns with a check (P3, P18).

### 5.7 Decrements and the paid-up stock

Two populations (active, paid-up), five exits (death active and paid-up, lapse without
value, surrender active and paid-up, maturity active and paid-up) and one transfer
(conversion to paid-up). Order in a month: death on the opening lives; discontinuance on
the survivors of death at a premium due date, at the per-instalment rate
`1 - (1 - q)^(gap / 12)`, split into lapse without value (before the paid-up years),
surrender (the cash proportion) and conversion (the rest); after the premium term, active
lives surrender at the paid-up surrender rate monthly; paid-up lives surrender monthly;
maturity sweeps everyone left at the end of the term. Mortality `min(0.999, table(age -
female setback) x multiplier + flat extra while in its term + catastrophe addition in the
first 12 months)`, monthly `1 - (1 - q)^(1/12)`. Reserving applies its margins; `mc` reads
`be`. The paid-up amounts (sum assured and bonus) roll forward with the
survival of paid-up lives and adds each month's conversions at the converting policy's
paid-up proportion and vested bonus. Exhaustiveness (P1) and the stock reconciliation
(P16) are checks.

### 5.8 Asset share

Per policy in force, on three paths: the selected scenario (`be`), the central path (for
the reserve floor and the reserving view) and the market-consistent path (risk-free).
The ladder, in order, with each rung a column: opening; plus premium (due instalment x
active share of in force); less commission; less acquisition expense (policy month 1
only, inflated); less maintenance expense (inflated from the valuation date) = the
measurement point, on which surrender values are struck; less the cost of deaths
(benefit less asset share released), of surrenders, of lapses without value (negative:
the released asset share is credited to survivors), claim expense, the shareholder
transfer (a ninth of what this month's declaration costs), the cost of capital
(hurdle rate on a proxy base: control level x (factor 1 x max(asset share, 0) + factor 2 x
max(0, guaranteed benefit - asset share))), each spread over the month's survivors; plus
investment return on the balance after every cashflow; less tax on the investment
income; closing (nil at maturity and outside the term). The maturity payment, the cost of
the maturity guarantee and smoothing, and the amount absorbed by the estate are columns.
A ladder reconciliation column is nil every month. Opening asset share comes from the
policy table.

### 5.9 Unit guarantee, bonus cost and the 90:10 rule

The present value of one unit of guaranteed benefit is a backward recursion over the
policy's exits on each basis (deaths and maturities pay the unit; surrenders pay the bonus
surrender scale), discounted at that basis's rate. The cost of a declaration is the bonus
vesting x the unit PV x the active share; the shareholder transfer is exactly one-ninth of
it and the total cost to the fund is it divided by 0.9. The cost at "ten per cent" and
the understatement are diagnostic columns (P6, P17).

### 5.10 Surrender values and paid-up benefits

GSV = premium scale (by policy year: nil in year 1, the prescribed years, linear grading
from year 8 to the third-last year, 90% in the last two) x total premiums paid + bonus
scale (nil before its first year, linear from the start rate to the maturity rate) x
vested bonus. The GSV uses the be vested bonus on every basis (workbook call). SSV by
`ssv_basis` (5.4 table). Surrender value `max(GSV, SSV)` with a which-binds flag; the
SSV-overtakes-GSV duration is an output. PV of paid-up benefits uses the comparator
discount rate. Paid-up benefits per paid-up policy are stock averages.

### 5.11 Cashflows, reserve and liabilities

Per basis, identical columns: premium, commission, acquisition, maintenance and claim
expense, death, maturity and surrender benefits (benefit-outgo presentation: bonuses
inside the benefits when paid), reversionary bonus cost (bonus-cost presentation,
reconciled to the benefit-outgo presentation, P19), shareholder transfer, start-of-month
and end-of-month timing split, net outgo, liability by backward recursion and by
discounted summation (P15, P20). Reserve: raw gross premium value by backward recursion
of the floored reserve; floors in order zero, surrender value (central path), paid-up value
(policies paid-up at the valuation date); the floored value is what is rolled back; which
floor binds is a column; the floor adjustment and the roll-forward overshoot equal the
adjustment with interest (P21); sum at risk `SA on death + vested - reserve`, floored at
zero for capital. Reserving reserve at least the best estimate liability is reported per
policy (P5).

### 5.12 Participating fund, estate and surplus

Fund assets roll forward from asset shares plus estate on the net cashflows at the fund
return after tax; the estate rolls forward less the amounts the asset shares do not cover
(5.8), at the same return; the identity assets = asset shares + estate holds every month
(P7). Surplus arising on the reserve, analysed into mortality, surrender and lapse,
maturity, expense, investment, shareholder transfer and release from flooring, with a
residual that must be immaterial (P8). Policyholder distribution, one-ninth transfer,
total cost to the fund; estate as a percentage of liabilities; estate never negative on
the aggregate (P9). `estate_absorbs` switch: the cost of guarantee falls on the estate
(1) or on shareholders (0).

### 5.13 Switches (data, not code paths)

`bonus_mode` (0 declared rate, 1 derived rate), `payout_target` (1.0), `estate_absorbs`,
`ssv_basis`, `coverage_unit_basis` (0 SA on death + vested, 1 total including expected
terminal bonus), and the stress selector through StressCapital rather than a switch.

### 5.14 Capital, profit and value

Required solvency margin = factor 1 x reserve + factor 2 x max(0, sum at risk), where the
sum at risk includes vested bonus and excludes terminal bonus (P14); capital held = control
level x requirement; the proxy-versus-actual gap is a column. Profit before tax =
shareholder transfer + interest on capital (workbook definition); tax with losses carried
forward and never negative (P29); contingency appropriation after tax; distributable
profit after the increase in capital. MCEV on the `mc` basis: PVFP, frictional cost as the tax
and investment charges on what required capital earns at risk-free rates (never negative, U4),
CRNHR on the non-hedgeable capital subset, VIF, MCEV; the capital identity (P27) and the
independent second build (P28). TVOG from the scenario set (G7). The traditional VIF at
the hurdle rate is an output.

### 5.15 Bonus supportability

Payout at maturity over the asset share at maturity against `payout_target` (P10); the
supportable reversionary rate by closed form holding the terminal scale; cost of
guarantee `max(0, guaranteed benefit - asset share)` discounted; cost of smoothing
`payout - asset share`; per path in a scenario run, with mean and worst case (P11). The
calibration run (G8) solves for the rate on each basis with the asset share on that
basis's return; it reproduces the three workbook rates on its basis. The sensitivity grid
shows the payout ratio by rate.

### 5.16 IFRS 17 and stress capital

Variable fee approach, using the UL VFA machinery: underlying items are the par fund
assets attributed to the policy (its asset share); the entity's share is the one-ninth
transfer; fulfilment cashflows on the IFRS 17 (risk-free) curve by two algorithms (P22);
risk adjustment by cost of capital on the non-financial capital subset with unwind and
release (P23); coverage units by `coverage_unit_basis`, provided to lives in force at the
start of the month and discounted; CSM moved by the change in the entity's one-ninth share;
insurance service result equals the two releases (P24); CSM and loss component never both
positive (P25); CSM nil by the end of coverage (P26); day one: liability for remaining
coverage equals the loss component (P13). Investment component = surrender value paid.
Grouping by annual cohort and profitability group through the existing IFRS 17 runs.
StressCapital: mortality level and catastrophe, discontinuance up and down, expense level
and inflation, equity (instantaneous fall of the equity component at t = 1), interest up
and down (parallel shift). Three nested capital scopes: full (held by the shareholder), ex
interest (CRNHR), ex interest and equity (risk adjustment).

### 5.17 Outputs

Aggregate entries by basis layer (`_reserving`, `_BE`, `_MC`), with fund-level entries
(assets, estate, surplus by source, distribution) on `be`. Seriatim at step 0: reserve,
raw GPV, binding floor code, surrender value, asset share, BEL, MC liability, required
margin, capital, traditional VIF, PVFP, frictional cost, CRNHR, VIF, MCEV, payout ratio,
cost of guarantee, cost of smoothing, sum at risk, AP, SA. Annual aggregation (the
workbook's Analysis sheet) through the existing calendar or policy-year output keys.

### 5.18 Demo and saved results

`avk demo generate` writes an invented PARTICIPATING basis and a book generator that
covers every mechanism (new business, the 105% and 7x floors, durations either side of
the terminal bonus threshold, limited pay after its term, paid-up early and late, surrender
in year 2, the SSV crossover, maximum entry age, minimum age with maximum term, monthly
mode, asset share below and above the guarantee, revived, and invalid records for the
validation tests). Saved results at 10k on the existing pattern; opening vested bonus and
asset share are derived consistently from the declared rates and a historic return.

## 6. Verification

1. Every workbook check P1 to P30 and U1 to U5 becomes a test (the product checks P10 to
   P12 report rather than fail on the demo where the workbook says they may).
2. An independent scalar oracle (`tests/participating/oracle.py`) replicates the
   workbook's arithmetic for one policy on every basis and path. Privately it is
   reconciled with the workbook: the full monthly grid of the workbook's selected policy
   and the stored per-policy results of all 20 demonstration policies. In the repository
   the kernel is reconciled with the oracle on the demo with `avk.testing.parity`.
3. Private reconciliation of the kernel itself on the workbook's basis and book
   (`C:\avkwt\_ref\par\recon\`, outside the repository), per policy, every headline figure.
4. Batch and thread invariance, NUMBA_DISABLE_JIT guard, existing saved tables
   byte-identical, every CLAUDE.md check.

## 7. Phases

| Phase | Scope | Worker |
|---|---|---|
| P0 | Design, tracker, prompts, private extracts | Orchestrator |
| P1 | Inputs and contracts: family ports, bindings, features, formats and tables, validation, preparation, factory and skeleton product, demo basis and book generator, docs skeleton | Claude session (Opus 5.5) |
| PO | Workbook replica oracle and its private reconciliation with the workbook | Codex |
| PL | Detailed task plans for P2a, P2b, P3, P4 from the design, the workbook column maps and the AVK code | Claude session (Opus 5.5) |
| P2a | Engine core: clocks, bonus, decrements, paid-up stock, asset share (three paths), unit guarantee and bonus cost, surrender values; kernel-versus-oracle parity | Codex |
| P2b | Cashflows, reserve and floors, par fund and estate, analysis of surplus, capital, tax, profit, MCEV, outputs, saved results, checks, docs | Codex |
| P3 | Supportability, scenario library and summaries, TVOG, calibration run, sensitivities, bonus mode | Codex |
| P4 | IFRS 17 VFA (measurement, roll-forward, groups) and StressCapital | Codex |
| PR | Private reconciliation of the kernel with the workbook | Orchestrator with Codex |
| P5 | Feature extensions (non-goals above), decided when reached | split when reached |
| PF | Integration review, performance, pull request to `main` | Orchestrator |

## 8. Orchestration and resilience

As UL: integration branch `feature/participating`; each phase on `par/<phase>-<slug>`
in a Codex clone `C:\avkwt\par-<phase>` or an app worktree; workers commit locally, keep
`docs/superpowers/plans/par-<phase>-log.md` current, never push and never touch `main` or
`feature/participating`; the orchestrator reviews, runs the checks, merges, pushes and
updates the tracker; a stopped worker resumes from its log and last commit. One heavy test
run on the machine at a time.

## 9. Calls made by the orchestrator

1. Product code `PARTICIPATING`; regime `IRDAI_2024`.
2. The workbook (v2.1) governs arithmetic where it differs from the model specification.
3. One scenario variable for the fund return; a separate central path for reserving.
4. SSV default asset share (workbook), with PV-of-paid-up and greater-of switches.
5. Estate as per-policy columns summing to the portfolio estate; opening estate per
   policy as product data.
6. Miscellaneous surplus (lapse without value, death and surrender profit) credited to
   surviving asset shares (workbook register).
7. Tax charged in the asset share on investment income; GPV before tax (workbook).
8. GSV from the be vested bonus on every basis (workbook).
9. Cost of capital in the asset share on the proxy base (workbook).
10. Bonus rate an input; supportability tested in the kernel; calibration a run.
11. Mortality: the public demo uses an invented table; the private reconciliation uses the
    workbook's table.

## 10. Left to builders

Exact column, field, format and output names; module split; demo calibration; which shared
components are reused (only where the semantics match exactly); performance tuning.

## 11. Amendments after the PL plans and the oracle (2026-12-04)

These override the sections they name.

1. 5.4: the high-inflation path's expense addition is not live in the workbook (its expense
   formulas do not read the scenario). The kernel keeps `expense_inflation_add` as a
   scenario variable and the library writes it for path 8; the private reconciliation sets
   it to zero to match the workbook.
2. 5.13: the workbook's estate switch has no live effect. `estate_absorbs = 1` (default)
   is the workbook; `estate_absorbs = 0` charges the cost of guarantee and smoothing to the
   shareholder instead of the estate, as the P2b plan defines it, pinned by hand-computed
   tests.
3. 5.14: the workbook's TVOG is the undiscounted mean, over the eight paths, of the
   maturity guarantee cost less the central path's, deducted once from VIF. The kernel
   reproduces it under that name and also reports a discounted path-mean as a separate,
   documented output.
4. 5.14 and 5.16: CRNHR and the IFRS 17 risk adjustment in the workbook run off a single
   capital figure at step 1 on a driver. First delivery: the step-1 capital is
   `flat + ratio x driver(1)` from product parameters (parity with the workbook). P4 adds
   per-policy stress capital from StressCapital as an alternative source.
5. 5.16: coverage-unit basis 1 uses the maturity benefit (the workbook's formula), not the
   death benefit plus expected terminal bonus.
6. 5.17: AVK has no calendar or policy-year aggregation in the run layer. The monthly
   aggregate output carries every figure; an annual analysis view (the workbook's Analysis
   sheet) is deferred to the final phase.
7. 6: check P19 is the timing split of the cashflows (start-of-month and end-of-month items
   reconcile to the total), not a bonus-cost reconciliation; the bonus-cost presentation
   is reconciled to the benefit-outgo presentation as its own test.
8. Workbook stored results: where BookResults disagrees with the live formulas (TVOG,
   VIF, MCEV, CRNHR, risk adjustment, recognition margin, CSM, loss component) the live
   formulas are the reference.
9. P5 scope (maintainer decision, 2026-12-05): two optional dynamic features, both off by
   default. Switched off, every PARTICIPATING column is bit-identical to the first delivery
   and oracle parity with the workbook is unchanged.
   - A dynamic bonus rule (management action). On the best-estimate and market-consistent
     bases, each anniversary's reversionary rate is set by an explicit rule from that
     path's state before the declaration (for example last month's closing asset share
     against the guaranteed benefit), within a floor, a cap and a maximum change per year.
     The rule reads only earlier values, so it is not the in-kernel iteration the
     anti-goals exclude. The reserving basis keeps its prescribed valuation rate.
   - Dynamic lapses. On the same bases, a bounded multiplier on the discontinuance and
     paid-up surrender rates responds to a path-dependent driver (for example a cut in the
     bonus rate, or a market rate above the credited rate), so the eight-path library and
     TVOG reflect policyholder behaviour.
   The P5 plan fixes the rules, parameters, tests and the reference used for parity.
