import { productLabel } from "./labels";
import { runTypeLabel } from "./format";

export const blocks: Record<string, string> = {
  SolvencyII: "Solvency_II", USReserves: "US_Reserves", USAnnuityReserves: "US_Annuity_Reserves",
};

export type Settings = Record<string, unknown>;
type Kind = "number" | "money" | "amounts" | "date" | "currency" | "text" | "curve" | "csv" | "paths" | "run" | "flag" | "group" | "products" | "rules" | "adjustment";
type Context = { products: string[]; made: string[]; get: (path: string) => unknown; modern: boolean };
export type Row = [path: string, label: string, kind: Kind, help: string, when?: (c: Context) => boolean];
const test = ({ get }: Context) => !!(get("Exclusion_Test") || (get("Single_Scenario_Products") as string[])?.length);
const funds = ["Guarantees.Assets", "Guarantees.Correlations"];
const drawn = ["Guarantees.Interest_Volatility", "Guarantees.Mean_Reversion", "Guarantees.Seed", ...funds];
const generated = ({ get }: Context) => !get("Guarantees.File");
// Funds need volatilities of their own. A field that already holds a value stays, so it can be cleared.
const needsFunds = ({ made }: Context) => made.includes("UNIT_LINKED") || made.includes("PARTICIPATING");
const interestOnly = (c: Context) => generated(c) && (!needsFunds(c) || c.get(drawn[0]) != null);
const withFunds = (c: Context) => generated(c) && (needsFunds(c) || funds.some(key => c.get(key) != null));
const workbook = ({ get }: Context) => /\.xlsx$/i.test(String(get("Curve.Path")));
const scenarios = ["Exclusion_Scenario_File", "Test scenarios", "csv", "Choose the 16 published exclusion scenarios from the valuation team."] satisfies Row;
/** The riders whose cover can be health business. */
export const HEALTH_RIDERS = ["ACCIDENTAL_DEATH_RIDER", "CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER"];
const assets: Row[] = [
  ["Starting_Yield", "Starting yield", "number", "Use the annual portfolio yield after default costs and investment expenses from the investment report."],
  ["Asset_Term_Years", "Asset term (years)", "number", "Use the replacement Treasury maturity in the investment plan. Enter 1 to 30 whole years."],
  ["Reinvestment_Spread", "Reinvestment spread", "number", "Use the planned annual spread above Treasury yields after defaults and investment expenses."],
];
const options: Row[] = [
  ["Scenario_File", "Stochastic scenarios", "csv", "Choose the valuation team’s economic paths. Without them the minimum reserve stays blank if a stochastic reserve is needed."],
  ["Alternative_Spread", "Alternative spread", "number", "Use the net spread for the alternative bond mix from the investment plan. Leave blank to use only the planned mix."],
  ["Interest_Maintenance_Reserve", "Interest maintenance reserve", "amounts", "Use the pre-tax allocation in the statutory accounts. For annuities include only principle-based business. Default 0."],
];
const fields: Record<string, { first: Row[]; more: Row[] }> = {
  USReserves: {
    first: [scenarios, ...assets],
    more: [
      ...options,
      ["Starting_Assets", "Starting assets", "amounts", "Use the assets allocated in the investment ledger. Otherwise the run solves for them.", ({ get }) => !!get("Scenario_File")],
      ["Additional_Amount", "Additional reserve", "amounts", "Use the amount in the company’s life reserve calculation under section 5.E. Default 0.", ({ get }) => !!get("Scenario_File")],
      ["Exclude_Deterministic_Reserve", "Omit the deterministic reserve", "flag", "Follow the whole life valuation policy. Both tests must pass and there must be no stochastic scenarios. Off by default.", ({ made, get }) => made.includes("US_WHOLE_LIFE") && !made.includes("US_UNIVERSAL_LIFE") && !get("Scenario_File")],
    ],
  },
  USAnnuityReserves: {
    first: assets,
    more: [
      ["Principle_Based_From", "First principle-based issue date", "date", "Your company declares the earliest issue date covered by principle-based reserves. Use the adoption record. Enter a date from 1 January 2026 to 1 January 2029. There is no default."],
      ...options,
      ["Aggregate", "Value both products together", "flag", "Your company declares that it manages both risks together under one asset and liability strategy. Check the investment mandate and disclose the effect. Off by default.", ({ products }) => products.length > 1],
      ["Exclusion_Test", "Apply the exclusion test", "flag", "Follow the valuation policy. You need test scenarios, a limit and the change in mortality improvement. Off by default."],
      ["Single_Scenario_Products", "Use the single scenario test", "products", "Your company certifies that cash flows are stable and do not respond to interest rates. Check the certification record and supply test scenarios and a limit. None by default.", ({ made }) => made.includes("US_INCOME_ANNUITY")],
      [...scenarios, test],
      ["Exclusion_Limit", "Exclusion limit", "number", "Both tests need the smaller of 0.06 and the reporting threshold in your materiality policy.", test],
      ["Improvement_Change", "Change in mortality improvement", "number", "Use the larger of 0.01 and the margin in the mortality improvement study.", ({ get }) => !!get("Exclusion_Test")],
    ],
  },
  SolvencyII: {
    first: [
      ["Currency", "Curve currency (three letters)", "currency", "Use the code on the published curve. It must agree with the run currency."],
      ["Curve.Path", "Risk-free curve", "curve", "Choose the European insurance supervisor’s workbook or your rates table for the valuation date. Capital also needs upward and downward stresses."],
    ],
    more: [
      ["Curve.Column", "Curve column", "text", "Copy the workbook heading. Older country sheets need it outside the euro. Otherwise the currency selects the column.", workbook],
      ["Curve.Phasing_In", "Use phasing-in sheets", "flag", "Check the workbook and the company’s transition approval. Off by default.", c => workbook(c) && c.modern],
      ["Reinsurer_Default_Probability", "Annual reinsurer default probability", "number", "Required with a treaty. Use the credit risk assessment. Enter 0 only for no default risk."],
      ["Rule_Version", "Rules to apply", "rules", "Follow the reporting instructions. The valuation date normally decides."],
      ["Risk_Margin_Capital", "Yearly capital for the risk margin", "csv", "Choose the capital projection from year zero. Without this table or a capital calculation, no risk margin is added."],
      ["Volatility_Adjustment", "Volatility adjustment", "adjustment", "Check the company’s approval. Earlier rules use the published adjustment. Later rules need the sensitivity ratio, smoothing point and ultimate rate. Off by default."],
      ["Volatility_Adjustment.Sensitivity_Ratio", "Spread sensitivity ratio", "number", "Required. Use the credit spread sensitivity ratio from the company’s asset and liability study."],
      ["Volatility_Adjustment.First_Smoothing_Point", "First smoothing point (years)", "number", "Required for a workbook. Copy the first smoothing maturity from the supervisor’s parameters unless supplied in the curve."],
      ["Volatility_Adjustment.Ultimate_Forward_Rate", "Ultimate forward rate", "number", "Use the long-term annual rate from the supervisor’s parameters if missing from the curve."],
      ["Volatility_Adjustment.Risk_Corrected_Spread", "Risk-corrected spread", "number", "Use the supervisor’s spread after credit losses. Required if the curve gives no adjustment."],
      ["Volatility_Adjustment.Last_Liquid_Forward_Rate", "Last liquid forward rate", "number", "Use the last observable forward rate from the supervisor’s parameters if missing from the workbook."],
      ["Volatility_Adjustment.Last_Forward_Weight", "Last forward weight", "number", "Use the supervisor’s weight for the final forward rate if the workbook cannot supply it."],
      ["Volatility_Adjustment.Macro_Adjustment", "Euro macroeconomic adjustment", "number", "Use the country adjustment from the supervisor’s release. Default 0.", ({ get }) => get("Currency") === "EUR"],
      ["Volatility_Adjustment.Convergence_Speed", "Annual convergence speed", "number", "Use the extrapolation parameter from the curve specification. Default 0.11, or 0.40 for Swedish kronor."],
      ["Guarantees", "Value guarantees on many market paths", "group", "Use the reporting plan. This adds the time value of the guarantees of universal life, unit-linked and participating policies. Off by default.", c => c.made.includes("UNIVERSAL_LIFE") || needsFunds(c)],
      ["Guarantees.Paths", "Number of paths", "number", "Required, an even number. 100 paths are enough to try it. Take 1,000 for a figure that counts."],
      ["Guarantees.Paths_For_Capital", "Paths for the capital requirements", "number", "An even number up to the number of paths. Fewer paths make the run faster. By default all paths are used.", ({ get }) => !!get("Capital")],
      ["Guarantees.Interest_Volatility", "Annual interest rate volatility", "number", "Required without a file of paths. Use the figure that the investment team fitted to market prices.", interestOnly],
      ["Guarantees.Participating_Shares", "Participating share class", "text", "Enter the ret_* name for shares in the volatility table or your file of paths.", ({ made, get }) => made.includes("PARTICIPATING") || get("Guarantees.Participating_Shares") != null],
      ["Guarantees.Assets", "Volatility of interest rates and funds", "csv", "Required without a file of paths. Choose the investment team’s table with one row for interest rates and one for each asset class.", withFunds],
      ["Guarantees.Correlations", "Correlations", "csv", "Required with the volatilities. Choose the table with every pair of their rows.", withFunds],
      ["Guarantees.Mean_Reversion", "Annual mean reversion", "number", "Required without a file of paths. Take it from the same fit as the volatility. It can be 0.", generated],
      ["Guarantees.Seed", "Seed", "number", "Required without a file of paths. Any whole number. The same number gives the same paths again.", generated],
      ["Guarantees.File", "Your own paths", "paths", "Choose paths made for the curve of this run, in place of the volatility, mean reversion and seed.", ({ get }) => !drawn.some(key => get(key) != null)],
      ["Capital", "Calculate capital requirements", "group", "Use the reporting plan. This adds solvency and minimum capital requirements and enables the balance sheet. Off by default."],
      ["Capital.Assets", "Investments", "csv", "Choose the holdings register at market value. Otherwise no investments are included."],
      ["Capital.Symmetric_Adjustment", "Symmetric equity adjustment", "number", "Use the supervisor’s equity adjustment at the valuation date. Default 0.", ({ get, made }) => !!get("Capital.Assets") || made.includes("UNIT_LINKED")],
      ["Capital.Annuities_Open_To_Revision", "Annuities open to revision", "products", "Check policy terms for increases due to law or health. None by default."],
      ["Capital.Group_Business", "Group business", "products", "Select group contracts from the policy register for the higher mass lapse stress. None by default."],
      ["Capital.Health", "Value riders as health business", "group", "Use it where illness, accident or disability cover can be separated from the life contract. Otherwise riders count with the life risks.", ({ made }) => made.some(code => HEALTH_RIDERS.includes(code))],
      ["Capital.Health.Products", "Riders that are health business", "products", "Select the riders that the health module takes out of the life risks. At least one is required."],
      ["Capital.Health.Mass_Accident_Ratio", "Mass accident ratio", "number", "Take the ratio of the insured persons’ country from Annex XVI of Delegated Regulation 2015/35. For example, 0.002 is 0.2%."],
      ["Capital.Bonus_Cut", "Reduction in bonuses", "number", "Use the share of losses passed on under the bonus policy. Default 0.", ({ made }) => made.includes("PARTICIPATING")],
      ["Capital.Minimum_Capital_Floor", "Minimum capital floor", "money", "Check the statutory minimum in local currency. The default is 4 million euros for euro runs and no absolute floor otherwise."],
      ["Capital.Tax_Rate", "Tax rate", "number", "Use the rate in the tax calculation for losses under stress. Default 0."],
      ["Capital.Net_Deferred_Tax_Liability", "Net deferred tax liability", "money", "Use the liability in the tax accounts. Leave at zero if you report a net tax asset. Default 0."],
      ["Capital.Supported_Future_Tax_Relief", "Future tax relief", "money", "Use the relief supported by the taxable profit forecast. Default 0.", ({ get }) => !!get("Capital.Tax_Rate")],
      ["Capital.Past_Years", "Use recorded premiums and expenses", "group", "Both years are required. Otherwise operational risk uses projected amounts."],
      ["Capital.Past_Years.Premiums", "Last year’s gross premiums", "money", "Take total premiums before reinsurance from the latest annual accounts."],
      ["Capital.Past_Years.Premiums_Year_Before", "Previous year’s gross premiums", "money", "Take total premiums before reinsurance from the preceding accounts."],
      ["Capital.Past_Years.Unit_Linked_Premiums", "Last year’s unit-linked premiums", "money", "Use the unit-linked share of gross premiums in the latest accounts. Default 0."],
      ["Capital.Past_Years.Unit_Linked_Premiums_Year_Before", "Previous year’s unit-linked premiums", "money", "Use the unit-linked share in the preceding accounts. Default 0."],
      ["Capital.Past_Years.Unit_Linked_Expenses", "Last year’s unit-linked expenses", "money", "Use expenses allocated to unit-linked policies in the latest accounts. Default 0."],
      ["Balance_Sheet", "Prepare the balance sheet", "group", "Requires capital. Use the solvency accounts at the valuation date. Off by default.", ({ get }) => !!get("Capital")],
      ["Balance_Sheet.Other_Assets", "Other assets", "money", "Use assets outside the investment register from the ledger. Default 0."],
      ["Balance_Sheet.Other_Liabilities", "Other liabilities", "money", "Use other debts from the ledger, excluding provisions, subordinated debt and deferred tax. Default 0."],
      ["Balance_Sheet.Net_Deferred_Tax_Asset", "Net deferred tax asset", "money", "Use the asset in the tax accounts only when the net tax liability is zero. Default 0.", ({ get }) => !get("Capital.Net_Deferred_Tax_Liability")],
      ...[1, 2, 3].map((tier): Row => [`Balance_Sheet.Subordinated_Tier_${tier}`, `Tier ${tier} subordinated debt`, "money", "Use the amount in this tier from the own funds register. Default 0."]),
      ["Balance_Sheet.Own_Shares", "Own shares", "money", "Use the value of shares held by the company in itself from the share register. Default 0."],
      ["Balance_Sheet.Foreseeable_Dividends", "Foreseeable dividends", "money", "Use the expected payout from the board’s dividend plan. Default 0."],
      ["Balance_Sheet.Opening_Run", "Earlier run for own funds movement", "run", "Choose an earlier Solvency II run with capital and a balance sheet in the same currency. Otherwise no movement is shown."],
    ],
  },
};

export function read(data: Settings, path: string): unknown {
  return path.split(".").reduce<unknown>((value, key) => (value as Settings)?.[key], data);
}

/** `made` holds the built-in product behind each product, so that a product of your own has the same fields. */
export function rows(type: string, data: Settings, products: string[], made: string[], date: string) {
  const get = (path: string) => read(data, path);
  const iso = date.replace(/^(\d\d)-(\d\d)-(\d{4})$/, "$3-$2-$1");
  const modern = get("Rule_Version") ? get("Rule_Version") === "from_2027" : iso >= "2027-01-30";
  const { first, more } = fields[type];
  return { first, modern, more: more.filter(([path, , , , when]) => {
    if (path.includes(".")) {
      const parent = get(path.slice(0, path.lastIndexOf(".")));
      if (!parent || typeof parent !== "object") return false;
    }
    return !when || when({ products, made, get, modern });
  }) };
}

const labels = new Map<string, string>([
  ["Run_Type", "Run type"], ["Valuation_Date", "Valuation date"], ["Projection_Term", "Projection term in years"],
  ["Products_to_run", "Products and riders"], ["future_mortality_improvement", "Future mortality improvement"],
  ["Output_seriatim_cf_flag", "Policy-month cashflows"], ["Batch_Size", "Policies in a batch"],
  ["Scenario_Summary", "Scenario summary"], ["Output_Request", "Output choices"], ["Dynamic_Lapse", "Dynamic lapse"],
  ["fiscal_start_month", "Fiscal year starts"], ["Technical_Provisions", "Technical provisions"],
  ["before_2027", "Rules up to 29 January 2027"], ["from_2027", "Rules from 30 January 2027"],
]);
for (const [type, block] of Object.entries(blocks)) {
  labels.set(type, runTypeLabel(type));
  labels.set(block, runTypeLabel(type));
  for (const [path, label] of [...fields[type].first, ...fields[type].more]) labels.set(path, label).set(path.split(".").at(-1)!, label);
}

// Settings that switch a part of the calculation on and hold the settings of that part.
const blockNames = new Set(["Guarantees", "Capital", "Health", "Past_Years", "Balance_Sheet", "Volatility_Adjustment"]);

/** Two parts of a run can use one name: `Assets` are investments under capital, and volatilities under guarantees. */
const labelOf = (key: string, part = "") => labels.get(`${part}.${key}`) ?? labels.get(key);

export function settingText(message: string) {
  return message
    .replace(/^.*invalid run configuration: (?:\d+ validation errors? for RunConfig\r?\n)?/, "")
    .replace(/\s*\[type=[^\n]*\]|^\s*For further information visit https:\/\/errors\.pydantic\.dev.*$/gm, "")
    .replaceAll("Value error, ", "")
    .replaceAll("Inputs.Scenarios", "economic scenarios")
    .replace(/\b(?:Solvency_II|US_Reserves|US_Annuity_Reserves|Capital|Health|Balance_Sheet|Curve|Past_Years|Volatility_Adjustment|Guarantees)(?:\.\w+)+/g,
      path => path.split(".").map((key, i, keys) => labelOf(key, keys[i - 1]) ?? key).join(" · "))
    .replace(/\b\w+\b/g, word => {
      if (/^US_[A-Z_]+$/.test(word)) return productLabel(word);
      if (/_2027$/.test(word) && word !== message) return labels.get(word)?.replace("Rules", "the rules") ?? word;
      if (word.includes("_") || blocks[word]) return labels.get(word) ?? word;
      return word;
    });
}

/** The server shortens changes to 80 characters, often partway through a file name. */
export function changeText(name: string, detail: string, settings: Settings) {
  if (!Object.values(blocks).includes(name)) return settingText(detail);
  function describe(value: unknown, label: string, part: string): string[] {
    if (Array.isArray(value)) return [`${label}: ${value.map(productLabel).join(", ")}`];
    if (value === true || value === false) return [`${label}: ${value ? "on" : "off"}`];
    if (!value || typeof value !== "object") return [`${label}: ${settingText(String(value))}`];
    return Object.entries(value).flatMap(([key, item]) => {
      const name = labelOf(key, part);
      const inner = describe(item, name ?? `${label}, ${productLabel(key)}`, key);
      return name && item && typeof item === "object" && blockNames.has(key) ? [`${name}: on`, ...inner] : inner;
    });
  }
  const block = settings[name];
  return block ? describe(block, "", "").join("; ") : "Removed";
}
