# AVK beside other tools

Use this page to see whether another tool fits you better. It uses only what each project or vendor
says on its own public pages, read on 24 December and checked again on 25 December 2026. "Not stated" means that those pages did not
say it, not that the tool lacks it. Nothing here was measured against another tool.

Found a mistake, or a page that changed?
[Tell us](https://github.com/actuary-dev/actuary-valuation-kit/issues/new/choose).

## Which one to look at first

| You want | Look at |
|---|---|
| A company system with vendor support, many users and regulatory reporting | The commercial systems below |
| A library of example models in Python, in use since 2018 | [lifelib](https://lifelib.io/) |
| To build any model from Python formulas, like a spreadsheet | [modelx](https://modelx.io/) |
| A small framework for your own cash flow model | [cashflower](https://github.com/acturtle/cashflower) |
| Actuarial and financial mathematics, or economic scenarios, in Julia | [JuliaActuary](https://juliaactuary.org/) |
| Ready products valued in a browser, with an Excel workbook to check them | AVK |

## Open tools

| | AVK | lifelib | modelx | cashflower | JuliaActuary |
|---|---|---|---|---|---|
| Licence | Apache 2.0 | MIT | LGPL 3.0 | MIT | MIT for the packages whose licence is listed |
| Language | Python | Python | Python | Python | Julia |
| Public since | November 2026 | January 2018 | "In continuous development since 2017" | Not stated | Not stated |
| What you get | A valuation tool with ready products | Model libraries, some built on modelx | A general modelling system | A framework that writes the files of a new model | A family of packages |
| Models included | Term, three riders, credit life, unit-linked, participating, savings, two annuities, universal life, United States level term and whole life, US universal life with no-lapse guarantee, United States fixed and income annuities (reserve before VM-22 and under VM-22, without the standard projection) | Among others: basic life, annuity, savings, IFRS 17, economic curves, assets, and models for several countries | A term life and an option pricing example | None named | Life contingencies, mortality tables, yield curves, short-rate models, experience analysis |
| How you write a formula | A Python method in a component | A Python function in modelx | A Python function, "spreadsheet-like" | A Python function of time | Calls to Julia functions |
| Screen | In the browser | Spyder plug-in | Spyder plug-in | Graph of the model | Not stated |
| Excel | Reads policy files, writes a workbook that recalculates | Reads Excel input | Saves data as Excel or CSV | Not stated | Not stated |

**Where they are ahead of AVK:**

- lifelib and modelx have years of public use, videos, a gallery and a discussion forum. AVK is new.
- lifelib covers models AVK does not have, such as assets, country models and an economic library.
- modelx can model anything, not only insurance products.
- JuliaActuary has its own mortality laws, short-rate models and a book.

**Where AVK may suit you:** you want a result before you write a model, an approval step before each
run, or a workbook a reviewer can follow. [What was checked](validation-report.md) lists each second
calculation and each fault found.

## Commercial systems

| | FIS Insurance Risk Suite (Prophet) | Moody's AXIS | Milliman Integrate | AVK |
|---|---|---|---|---|
| Scope, as stated | Standard actuarial libraries, assumption and production management, data integration | Pricing, valuation, financial reporting and risk analysis for life and annuity business | Pricing, financial planning, asset-liability management, reporting | Valuation, cases, stress capital, IFRS 17, Solvency II and United States reserves, each for [some products](capability-manifest.md) |
| Reporting bases named | IFRS 17, Solvency II, US GAAP LDTI, local GAAP | Statutory, tax, Solvency II, US GAAP, IFRS, embedded value; VM-20, 21 and 22 | "All major accounting and capital regimes" | IFRS 17, [Solvency II](solvency-ii.md), VM-20 and VM-22 without the standard projection, each for some products. No reporting templates |
| Large runs | CPU and GPU, on premises or cloud | Managed cloud and pay-per-use compute | Cloud service | One computer |
| Controls | Audit trail, version control, role-based access | "Integrated governance, controlled access", SOC reports | Operations team, 24/7 monitoring | A record of each run and approvals in files, for one user at a time |
| Support | Professional services, training | Specialists, training, documentation | Consultants and operations team | Community issues on GitHub. No contract |
| Price | "Reach out for pricing details" | Not stated | Not stated | Free |
| Formulas | "Transparent open code" | Custom coding through formula tables | Can be customised | All open source |

**Where they are ahead of AVK:** almost everywhere a company needs more than a calculation. They cover
more products and regimes, model assets, run on large compute, serve teams and come with support. AVK
is not a replacement for them. It can serve as a second, open calculation of a product that both
cover, for teaching, or for a prototype.

WTW RiskAgility FM and other systems are not in the table, because their pages could not be read on
that date.

## Sources

- lifelib: [site](https://lifelib.io/), [repository](https://github.com/lifelib-dev/lifelib)
- modelx: [site](https://modelx.io/), [repository](https://github.com/fumitoh/modelx),
  [documentation](https://docs.modelx.io/en/latest/)
- cashflower: [repository](https://github.com/acturtle/cashflower), [site](https://cashflower.acturtle.com/)
- JuliaActuary: [site](https://juliaactuary.org/), [packages](https://juliaactuary.org/packages),
  [repositories](https://github.com/JuliaActuary)
- FIS: [Insurance Risk Suite](https://www.fisglobal.com/products/fis-insurance-risk-suite)
- Moody's: [actuarial modeling](https://www.moodys.com/web/en/us/solutions/capital-management/actuarial-modeling.html),
  [AXIS Cloud](https://www.moodys.com/web/en/us/solutions/capital-management/actuarial-modeling/axis-cloud.html)
- Milliman: [Integrate](https://integrate.milliman.com/en), [about](https://integrate.milliman.com/en/About-us)

Prophet, AXIS, Integrate and the other names belong to their owners. AVK is not connected with them.
