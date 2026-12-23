import type { RunFileInfo, RunMeta } from "@/api/types";
import { runTypeLabel } from "./format";
import { productLabel } from "./labels";

/** What choosing a question does without the assistant; with it, the text is asked as it is. */
export type Deed = { is: "run"; file: string } | { is: "read"; run: string } | { is: "compare"; a: string; b: string } | { is: "ask" };

export interface Question {
  id: string;
  text: string;
  detail: string;
  /** Other words a person may type for the same thing. */
  words: string;
  deed: Deed;
}

const day = (date: string | null) => {
  const found = date ? new Date(`${date}T00:00:00`) : null;
  return found && !Number.isNaN(found.getTime()) ? found.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }) : null;
};

const RUNS: Record<string, { text: (date: string | null) => string; words: string }> = {
  Valuation: { text: (date) => `What are the liabilities of this book${date ? ` on ${date}` : ""}?`, words: "value worth reserve reserves valuation best estimate liability profit run" },
  Sensitivities: { text: () => "Which assumption moves the result most?", words: "sensitivity sensitivities what if lapse mortality expense interest shock case cases change higher lower" },
  StressCapital: { text: () => "How much capital do the stresses ask for?", words: "capital stress solvency risk margin scr cost" },
  TechnicalProvisions: { text: () => "What are the technical provisions, with the risk margin?", words: "technical provisions risk margin best estimate solvency" },
  IFRS17: { text: () => "What is the contractual service margin under IFRS 17?", words: "ifrs 17 csm contractual service margin fulfilment onerous group profit" },
};

/** Four to six questions the open book can answer, from its run files and its finished runs. */
export function questionsFor(files: RunFileInfo[], runs: RunMeta[], assistant: boolean): Question[] {
  const done = runs.filter((r) => r.status === "completed");
  const found: Question[] = [];
  const usable = files.filter((f) => !f.problem && f.run_type);
  for (const type of Object.keys(RUNS)) {
    const plain = usable.filter((f) => f.run_type === type && !f.roll_forward);
    const file = plain.find((f) => !f.cases) ?? plain[0] ?? (type === "Sensitivities" ? usable.find((f) => f.cases) : undefined);
    if (!file) continue;
    const what = [runTypeLabel(type), file.products.slice(0, 2).map(productLabel).join(" and ") + (file.products.length > 2 ? ` and ${file.products.length - 2} more` : "")].filter(Boolean).join(" · ");
    found.push({ id: `run-${file.file}`, text: RUNS[type].text(day(file.valuation_date)), detail: what, words: `${RUNS[type].words} ${what}`, deed: { is: "run", file: file.file } });
  }
  const roll = usable.find((f) => f.roll_forward);
  if (roll) found.push({ id: `run-${roll.file}`, text: "What moved since the last IFRS 17 closing?", detail: "IFRS 17 roll-forward", words: "roll forward rollforward movement ifrs 17 opening closing", deed: { is: "run", file: roll.file } });
  const pair = done.length > 1 ? done.slice(1).find((r) => r.run_type === done[0].run_type) : undefined;
  if (pair) found.unshift({ id: "compare", text: "What changed between my last two runs?", detail: `${pair.label} and ${done[0].label}`, words: "compare comparison difference changed moved why previous last", deed: { is: "compare", a: pair.id, b: done[0].id } });
  if (assistant && usable.length) found.splice(Math.min(2, found.length), 0, { id: "ask-lapse", text: "What if 10% more policyholders lapse?", detail: "A new run beside the base", words: "", deed: { is: "ask" } });
  if (done.length && found.length < 6) found.push({ id: "read", text: "What did my last run find?", detail: done[0].label, words: "latest last result results open show", deed: { is: "read", run: done[0].id } });
  return found.slice(0, 6);
}

const tokens = (text: string) => text.toLowerCase().match(/[a-z0-9]{2,}/g) ?? [];
const FILLER = new Set(["what", "is", "the", "of", "my", "this", "how", "do", "does", "to", "for", "in", "on", "me", "and", "are", "between", "much", "show", "book"]);

/** The questions that share words with what is typed, best first: used without the assistant. */
export function matching(typed: string, questions: Question[]): Question[] {
  const asked = tokens(typed).filter((word) => !FILLER.has(word));
  if (!asked.length) return typed.trim() ? [] : questions;
  const score = (q: Question) => {
    const known = tokens(`${q.text} ${q.words} ${q.detail}`);
    return asked.filter((word) => known.some((k) => k === word || (word.length > 3 && k.startsWith(word)) || (k.length > 4 && word.startsWith(k)))).length;
  };
  return questions.map((q) => ({ q, n: score(q) })).filter((s) => s.n > 0).sort((a, b) => b.n - a.n).map((s) => s.q);
}
