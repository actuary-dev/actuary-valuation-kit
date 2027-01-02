# What the Solvency II run covers

Read this page before you use a figure. It lists what AVK calculates, what it leaves out, and where it
simplifies. The [method](solvency-ii.md) has the formulas and the article behind each step.

**AVK is not an approved regulatory tool.** Every output row carries the rule version used, and the notes of
a run name the limits that apply to it.

## Products

Both rule versions, `before_2027` and `from_2027`, cover these products, and the ones you make from them.
The products of the United States are refused.

| Product | Best estimate | Time value of guarantees | Capital |
|---|---|---|---|
| Term, credit life | Yes | Has none of its own | Life risks |
| Savings without profits | Yes | Not calculated | Life risks |
| Universal life, unit-linked | Yes | With a `Guarantees` block | Life risks; for unit-linked also the fall of share funds |
| Participating | Yes | With a `Guarantees` block, bonuses follow each path | Life risks, and the relief from lower bonuses |
| Immediate and deferred annuity | Yes | Not calculated | Life risks, longevity among them |
| Accidental death, critical illness and disability riders | Yes | Has none of its own | Life risks, as part of the life contract, or the health module if you name them |

Interest rate, default and operational risk apply to every product.

## Rules

| Part of the rules | AVK does | AVK does not |
|---|---|---|
| Risk-free curve (Dir 77a) | Reads the file EIOPA publishes, or your own curve, and adds the volatility adjustment | Build the curve from market prices; the matching adjustment; the transitional measures |
| Best estimate (Dir 77, DR 28 to 35) | Projects every policy to the end of its term | Cut off premiums beyond the contract boundary (DR 18): your policy file must do that |
| Reinsurance (Dir 81, DR 42, DR 61) | Recoverables and the adjustment for default | Collateral of the reinsurer |
| Risk margin (Dir 77(5), DR 37 to 39) | Recalculates the life capital for every future year | Market risk in it: the effect of share prices on later unit-linked charges is taken as nil |
| Life module (DR 136 to 143) | All seven risks | The separate mass lapse for group pension business, unless the run file asks for it |
| Health module (DR 144 to 163) | For the riders you name: the risks calculated like life insurance, mass accident, pandemic | Business calculated like non-life insurance, medical expenses, accident concentration, more than one country |
| Non-life module, intangible assets | Nothing | All of it |
| Market module (DR 164 to 188) | Interest rates, shares of type 1 and 2, spreads of bonds | Property, currency and concentration risk; long-term and strategic shares; infrastructure; securitisations; derivatives |
| Default (DR 189 to 202) | Reinsurers and banks (type 1) | Type 2 exposures such as debts of agents |
| Operational risk (DR 204) | Yes | |
| Loss absorption (DR 206, DR 207) | Lower future bonuses, by the share you give, and lower deferred tax, up to the liability you give | A test that future profits support a deferred tax asset |
| Minimum capital (DR 248 to 253) | Yes, for one life insurer | Insurers with life and non-life business |
| Own funds (Dir 87 to 98, DR 69 to 82) | Balance sheet, tiers, limits, both ratios, movement between two dates | Ancillary own funds, surplus funds, preference shares, holdings in banks |
| Groups, ring-fenced funds, internal models, reporting templates | Nothing | All of it |

## Simplifications, and which way they move the result

| Simplification | Effect |
|---|---|
| One path for guarantees without a `Guarantees` block | The time value is missing. It raises the best estimate of a guarantee that can only cost more, and can lower it where bonuses can be cut |
| With a `Guarantees` block, one volatility for all maturities, from your file | Guarantees far in or out of the money can differ from market prices |
| Lapses do not answer to interest rates or bonuses. Unit-linked lapses can answer to the fund | The time value is too low where policyholders use their options well |
| The time value runs off in later years with a driver, not with paths inside each year | Affects the risk margin alone |
| The volatility adjustment and the risk margin stay unchanged in every stress | As the rules ask (DR 83, Dir 77d(6)) |
| Surrender is the only way of leaving that mass lapse tests | Too low where becoming paid-up costs the insurer more |
| A reinsurer's premium and ceded amount stay fixed in every stress | Too high or too low, by the terms of the treaty |
| Riders count with the life risks unless you name them as health business | The life module adds them to the other life risks. The health module takes them apart, with other catastrophes |
| A critical illness rider has no health catastrophe | Too low if the contract also pays on disability after an accident |
| Riders of one insured are not joined with the main contract | A policy that gains and one that loses are chosen separately, so a risk can be higher |
| Bond funds of unit-linked policies do not fall when rates or spreads rise | The fall in later charges is missing, so market risk is too low |

## How the figures were checked

A second calculation, written from the method page without reading the code, agrees with every output table of
every product inside AVK's ordinary tolerances. The [validation report](validation-report.md) lists the tests. It
proves that AVK calculates what the page says. Whether the page fits your business is your judgement.
