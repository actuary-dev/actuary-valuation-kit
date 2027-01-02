import type { RunFileInfo, RunMeta, Workspace } from "@/api/types";
import { fmtDate, runTypeLabel } from "./format";
import { productLabel } from "./labels";
import type { ScreenId } from "@/shell/router";

/** What choosing a question does. */
export interface Case { Name: string; Shocks: Record<string, Record<string, number>> }
export type Part = "policies" | "policy" | "cover";
export type Deed = { is: "ask" } | { is: "run"; file: string; label?: string; cases?: Case[] } | { is: "read"; run: string; part?: Part; policy?: string } | { is: "page"; screen: ScreenId; run?: string } | { is: "compare"; a: string; b: string } | { is: "excel"; run: string; name: string };

export interface Question {
  id: string;
  text: string;
  detail: string;
  /** Other words a person may type for the same thing. */
  words: string;
  /** The sentences this answers. A sentence that fits goes before shared words. */
  asked?: RegExp;
  /** Offered only once something is typed. */
  typed?: true;
  /** The assistant does this better than a page, so a sentence goes to it when there is one. */
  talk?: true;
  deed: Deed;
}

const day = (date: string | null) => date && fmtDate(date, "long");

const RUNS: Record<string, { text: (date: string | null) => string; words: string; asked?: RegExp }> = {
  Valuation: { text: (date) => `What are the liabilities of this book${date ? ` on ${date}` : ""}?`, words: "value worth reserve reserves valuation best estimate liability profit run" },
  StressCapital: { text: () => "How much capital do the stresses ask for?", words: "capital stress solvency risk margin scr cost", asked: /capital|solvency|\bscr\b|stress/i },
  TechnicalProvisions: { text: () => "What are the technical provisions, with the risk margin?", words: "technical provisions risk margin best estimate solvency" },
  IFRS17: { text: () => "What is the contractual service margin under IFRS 17?", words: "ifrs 17 csm contractual service margin fulfilment onerous group profit", asked: /service margin|\bcsm\b/i },
};

const RISKS: [risk: string, words: RegExp, name: string][] = [
  ["mortality", /death|mortality|\bdie|dying/, "Deaths"],
  ["lapse", /lapse|surrender|\bleave/, "Lapses"],
  ["expense", /expense|\bcosts?\b(?! of capital)/, "Expenses"],
  ["inflation", /inflation/, "Inflation"],
  ["interest", /interest|discount|yield/, "Interest"],
];
const RATES = new Set(["inflation", "interest"]);
const AMOUNT = /(\d+(?:\.\d+)?)\s*(%|per ?cent|percentage points?|points?|bps?\b|basis points?)/;
const DOWN = /fall|fell|drop|lower|down|less|fewer|decreas|reduc|\bcut|minus|-\s*\d/;

/** One assumption moved by an amount: a share of a rate, or points of an interest rate. */
function shock(risk: string, name: string, amount: number, down: boolean): { label: string; case: Case } {
  const signed = (down ? -amount : amount) / 100;
  const points = RATES.has(risk);
  const unit = points ? (amount === 1 ? "point" : "points") : "percent";
  return {
    label: `${name} ${amount}${points ? ` percentage ${unit}` : "%"} ${down ? "lower" : "higher"}`,
    case: { Name: `${name} ${amount} ${unit} ${down ? "lower" : "higher"}`, Shocks: { [risk]: points ? { Additive: Number(signed.toFixed(8)) } : { Multiplicative: Number((1 + signed).toFixed(8)) } } },
  };
}

/** The assumption and the amount of a "what if", or null when the sentence names none. */
export function whatIf(typed: string): { risk: string; label: string; case: Case } | null {
  const text = typed.toLowerCase();
  const found = RISKS.filter(([, words]) => words.test(text));
  if (found.length !== 1 || !/what if|what happens|suppose|\bif\b|higher|lower|more|fewer|less|\bup\b|down|rise|fall|increase|decrease/.test(text)) return null;
  const [risk, , name] = found[0];
  const said = AMOUNT.exec(text);
  const amount = said ? Number(said[1]) / (/^b/.test(said[2]) ? 100 : 1) : RATES.has(risk) ? 1 : 10;
  const down = DOWN.test(text);
  return amount > 0 && !(down && !RATES.has(risk) && amount >= 100) ? { risk, ...shock(risk, name, amount, down) } : null;
}

/** The sliders on a result, each with how far it goes either way and its step: % of a rate, or points of interest. */
export const MOVES: [risk: string, most: number, step: number][] = [["mortality", 50, 5], ["lapse", 50, 5], ["interest", 2, 0.25], ["expense", 50, 5]];

/** One slider: its name, and where it stands in words and in figures. */
export function move(risk: string, by: number) {
  const name = RISKS.find(([r]) => r === risk)![2];
  return { name, text: by ? shock(risk, name, Math.abs(by), by < 0).label.slice(name.length + 1) : "No change", figure: by ? `${by > 0 ? "+" : "−"}${Math.abs(by)}${RATES.has(risk) ? " pt" : "%"}` : "0" };
}

/** Everything that was moved, as one case; null when nothing was. */
export function together(moves: Record<string, number>): { label: string; case: Case } | null {
  const each = Object.entries(moves).filter(([, by]) => by).map(([risk, by]) => shock(risk, move(risk, by).name, Math.abs(by), by < 0));
  if (!each.length) return null;
  const said = (texts: string[]) => texts.map((text, i) => (i ? text.replace(/^./, (c) => c.toLowerCase()) : text)).join(", ").replace(/, (?=[^,]*$)/, " and ");
  // The name is part of each output file's, so it stays short.
  return { label: said(each.map((one) => one.label)), case: { Name: each.length > 2 ? `${each.length} changes together` : said(each.map((one) => one.case.Name)), Shocks: Object.assign({}, ...each.map((one) => one.case.Shocks)) } };
}

/** A request to value or bring in a list. A question about one ("which of my policies…") is not. */
const IMPORT = /^\W*((please|can (i|we|you)|could (i|we|you)|how (do|can) (i|we)|(i|we) (want|need|would like) to|i'd like to|let me|let's)\s+)*((value|import|upload|load|bring|add|read|use|open|run|calculate|price)\b.*\b(my|own|our|import|upload|excel|csv|new|this)\b.*(polic|file|list|data|extract|book)|(import|upload)\b)/i;

const STANDARD = ([["mortality", 10, false], ["lapse", 10, false], ["lapse", 10, true], ["expense", 10, false], ["interest", 1, false], ["interest", 1, true]] as const)
  .map(([risk, amount, down]) => ({ risk, case: shock(risk, RISKS.find(([r]) => r === risk)![2], amount, down).case }));

/** The books an imported one continues, newest first: the list of the month before, and those before it. */
export function monthsOf(workspace: string, books: Workspace[]): string[] {
  const found: string[] = [];
  for (let id = books.find((b) => b.id === workspace)?.follows; id && !found.includes(id); id = books.find((b) => b.id === id)?.follows) found.push(id);
  return found;
}

/** What the open book can answer, from its run files and the finished runs. The first ones are
 * offered; the others answer what is typed. `shocks` are the assumptions its products can move. */
export function questionsFor(files: RunFileInfo[], every: RunMeta[], workspace: string | null, shocks: string[], typed = "", openRun: string | null = null, books: Workspace[] = []): Question[] {
  const runs = every.filter((r) => r.workspace === workspace);
  const done = runs.filter((r) => r.status === "completed");
  const found: Question[] = [];
  const usable = files.filter((f) => !f.problem && f.run_type);
  for (const type of Object.keys(RUNS)) {
    const plain = usable.filter((f) => f.run_type === type && !f.roll_forward);
    const file = plain.find((f) => !f.cases) ?? plain[0];
    if (!file) continue;
    const what = [runTypeLabel(type), file.products.slice(0, 2).map(productLabel).join(" and ") + (file.products.length > 2 ? ` and ${file.products.length - 2} more` : "")].filter(Boolean).join(" · ");
    found.push({ id: `run-${file.file}`, text: RUNS[type].text(day(file.valuation_date)), detail: what, words: `${RUNS[type].words} ${what}`, asked: RUNS[type].asked, deed: { is: "run", file: file.file } });
  }
  const what = "A new run beside the base";
  const plain = usable.find((f) => f.run_type === "Valuation" && !f.cases);
  const named = whatIf(typed);
  if (plain) {
    const cases = STANDARD.filter((c) => shocks.includes(c.risk)).map((c) => c.case);
    if (cases.length) found.splice(1, 0, { id: "sensitivities", text: "Which assumption moves the result most?", detail: `${cases.length} cases beside the base`, words: "sensitivity sensitivities what if lapse mortality expense interest shock case cases change higher lower", asked: /sensitiv|which assumption/i, deed: { is: "run", file: plain.file, label: "Sensitivities", cases } });
    const one = named ?? { risk: "mortality", ...shock("mortality", "Deaths", 10, false) };
    if (shocks.includes(one.risk)) found.splice(1, 0, { id: "what-if", text: `What if ${one.label.replace(/^./, (c) => c.toLowerCase()).replace(/^(deaths|lapses|expenses)/, "$1 are").replace(/^(inflation|interest)/, "$1 is")}?`, detail: what, words: "", asked: named ? /./ : undefined, deed: { is: "run", file: plain.file, label: one.label, cases: [one.case] } });
  }
  const roll = usable.find((f) => f.roll_forward);
  const moved = /roll.?forward|(opening|closing).*(opening|closing)|last (ifrs 17 )?closing/i;
  if (roll) found.push({ id: `run-${roll.file}`, text: "What moved since the last IFRS 17 closing?", detail: "IFRS 17, opening to closing", words: "roll forward rollforward movement ifrs 17 opening closing", asked: moved, deed: { is: "run", file: roll.file } });
  const last = done[0];
  const pair = done.slice(1).find((r) => r.run_type === last.run_type);
  if (pair) found.splice(2, 0, { id: "compare", text: "What changed between my last two runs?", detail: `${pair.label} and ${last.label}`, words: "compare comparison difference changed moved why previous last", asked: /last two runs/i, deed: { is: "compare", a: pair.id, b: last.id } });
  if (last && found.length < 6) found.push({ id: "read", text: "What did my last run find?", detail: last.label, words: "latest last result results open show", deed: { is: "read", run: last.id } });
  const more = (id: string, text: string, detail: string, asked: RegExp, deed: Deed) => found.push({ id, text, detail, words: "", asked, typed: true, deed });
  if (last) {
    // Another month is another valuation date, often in a book of its own.
    const alike = every.filter((r) => r.status === "completed" && r.run_type === last.run_type && r.products.join() === last.products.join())
      .sort((a, b) => b.valuation_date.localeCompare(a.valuation_date) || b.created.localeCompare(a.created));
    const now = alike.find((r) => r.workspace === workspace) ?? last;
    // The book of the month before goes ahead of an unrelated one of the same product.
    const older = alike.filter((r) => r.valuation_date < now.valuation_date);
    const line = [now.workspace, ...monthsOf(now.workspace, books)];
    const month = older.find((r) => line.includes(r.workspace)) ?? older[0];
    more("again", "Value the next month like the last one", "Import its list: the assumptions and the column answers are remembered", /\bsame as\b|\b(again|repeat|redo|re-?run)\b|\b(as|like) (we |i )?(did )?(in )?(the )?(last|previous)\b/i, { is: "page", screen: "import" });
    found.at(-1)!.talk = true;
    const months = /\b(compar\w*|differ\w*|chang\w*|mov(ed?|ing)|versus|vs)\b.*\b(month|quarter|year|last|previous|before)|\b(month|quarter|year)\b.*\b(compar\w*|differ\w*|chang\w*|mov(ed?|ing)|versus|vs)\b/i;
    if (month) more("months", `Compare ${day(now.valuation_date)} with ${day(month.valuation_date)}`, `${month.label} and ${now.label}`, months, { is: "compare", a: month.id, b: now.id });
    else more("months", "Compare this month with last month", "Needs a run at an earlier date: import last month's list and value it", months, { is: "page", screen: "import" });
    if (!month) found.at(-1)!.talk = true;
    // A follow-up is about the run last looked at, else the newest.
    const open = done.find((r) => r.id === openRun) ?? last;
    more("policies", "Which policies drive the change?", open.label, /(which|what) polic|polic\w* .*(change|drive|move)/i, { is: "read", run: open.id, part: "policies" });
    const policy = /polic(?:y|ies)\s+(?:(?:number|no)\b\.?\s*)?([\w./-]*\d[\w/-]*)/i.exec(typed)?.[1];
    more("policy", policy ? `Show policy ${policy} and how it is calculated` : "Show one policy and how it is calculated", open.label, policy ? /./ : /(one|single|a) policy|policy (number|no)\b/i, { is: "read", run: open.id, part: "policy", policy });
    more("excel", "Download the results as an Excel workbook", open.label, /^(?!.*(formula|by hand|check|audit)).*(excel|spreadsheet|xlsx|\bexport\b|\bdownload\b)/i, { is: "excel", run: open.id, name: open.label });
    more("workbook", "Make an Excel workbook I can check by hand", `Live formulas, from ${open.label}`, /formula|audit|workbook|by hand|(check.*(excel|spreadsheet|xlsx))|((excel|spreadsheet|xlsx).*check)/i, { is: "page", screen: "audit", run: open.id });
    more("cover", "What does this run not cover?", open.label, /\b(not|n.t) (cover|includ|contain|in this run)|\bcovers?\b|limit|left out|leaves? out|missing from/i, { is: "read", run: open.id, part: "cover" });
    more("pack", "Make a file a colleague can open", `A review pack of ${open.label}`, /send|share|colleague|hand over|\bpack\b|e-?mail|print/i, { is: "page", screen: "packs", run: open.id });
  }
  if (usable.length) more("rate", "Change a rate and see what it does", "Every assumption table of this book", /\b(change|edit|set|replace|adjust|update)\b.*\b(rate|rates|table|tables|assumption|assumptions|curve)\b/i, { is: "page", screen: "assumptions" });
  more("import", "Value my own list of policies", "From Excel or CSV, step by step", IMPORT, { is: "page", screen: "import" });
  const missing = (type: string) => usable.length > 0 && !usable.some((f) => f.run_type === type);
  if (missing("StressCapital")) more("setup-capital", "How much capital do the stresses ask for?", "This book has no stress run yet. Set one up", RUNS.StressCapital.asked!, { is: "page", screen: "setup" });
  if (usable.length && !roll) more("setup-roll", "What moved since the last IFRS 17 closing?", "This book has no opening position yet. Set one up", moved, { is: "page", screen: "setup" });
  return found;
}

export interface Task { group: "Value" | "Change" | "Understand" | "Use"; text: string; detail: string; deed: Deed | null }

/** The ten things most people come for, in plain words. One that cannot be done yet says what it waits for. */
export function tasksOf(found: Question[], runs: RunMeta[], workspace: string | null): Task[] {
  const q = (find: (q: Question) => boolean) => found.find(find);
  const by = (id: string) => q((one) => one.id === id);
  const first = q((one) => one.id.startsWith("run-"));
  const changed = runs.find((r) => r.workspace === workspace && r.status === "completed" && r.changes > 0);
  const task = (group: Task["group"], text: string, from: Question | undefined, waits: string, detail = from?.detail ?? waits): Task => ({ group, text, detail: from ? detail : waits, deed: from?.deed ?? null });
  const RUN = "After your first run";
  return [
    task("Value", "Value this book", first, "This book has no run file that can be used"),
    task("Value", "Import my own policies", by("import"), ""),
    task("Change", "Try a case", by("what-if"), "This book has no case to try", by("what-if")?.text),
    task("Change", "Change a rate", by("rate"), "This book has no run file that can be used", "Mortality, lapses, expenses, interest and the rest"),
    { group: "Understand", text: "See why the figure moved", detail: changed?.label ?? "After you try a case or change a rate", deed: changed ? { is: "read", run: changed.id } : null },
    task("Understand", "Compare two runs", by("compare"), "After your second run"),
    task("Understand", "Look at one policy", by("policy"), RUN),
    task("Understand", "See what a run does not cover", by("cover"), RUN),
    task("Use", "Export to Excel", by("excel"), RUN),
    { group: "Use", text: "Ask the assistant", detail: "In your own words, on any page", deed: { is: "ask" } },
  ];
}

const tokens = (text: string) => text.toLowerCase().match(/[a-z0-9]{2,}/g) ?? [];
const FILLER = new Set(["what", "is", "the", "of", "my", "this", "how", "do", "does", "to", "for", "in", "on", "me", "and", "are", "between", "much", "show", "book"]);

/** The questions a sentence asks, else those that share its words, best first. */
export function matching(typed: string, questions: Question[]): Question[] {
  if (!typed.trim()) return questions.filter((q) => !q.typed).slice(0, 6);
  const fits = questions.filter((q) => q.asked?.test(typed));
  if (fits.length) return fits;
  const asked = tokens(typed).filter((word) => !FILLER.has(word));
  if (!asked.length) return [];
  const score = (q: Question) => {
    const known = tokens(`${q.text} ${q.words} ${q.detail}`);
    return asked.filter((word) => known.some((k) => k === word || (word.length > 3 && k.startsWith(word)) || (k.length > 4 && word.startsWith(k)))).length;
  };
  return questions.map((q) => ({ q, n: score(q) })).filter((s) => s.n > 0).sort((a, b) => b.n - a.n).map((s) => s.q);
}
