// Plain names for AVK's variables: `MCEV_BEL_BE` is read as Best estimate liability.
// The vocabulary is the engine's (src/avk/outputs/labels.json) and the rules are those of
// src/avk/outputs/labels.py. tests/outputs/label_cases.json holds both to the same names.
// The Agent Console uses this file too, so it imports nothing but the vocabulary.
import book from "../../../src/avk/outputs/labels.json";

const names: Record<string, string> = book.names;
const words: Record<string, string> = book.words;
const groups: Record<string, string> = book.groups;
const CHANGES = [["_CHANGE_PCT", "change in %"], ["_CHANGE", "change"]];

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
const isUpper = (text: string) => text === text.toUpperCase() && text !== text.toLowerCase();
/** A name inside a longer one: its first letter small, unless it starts an acronym. */
export const inside = (text: string) => isUpper(text.slice(0, 2)) ? text : text.charAt(0).toLowerCase() + text.slice(1);
const fill = (template: string, text: string) => template.replace("{}", template.startsWith("{}") ? text : inside(text));

/** A name the vocabulary does not hold as a whole, word by word. */
function byWord(name: string): string {
  const capitals = name === name.toUpperCase();
  const parts = name.split(/[_\s]+/).filter(Boolean);
  let ending = "";
  if (parts.length > 1 && parts.at(-1)!.toLowerCase() === "if") {
    parts.pop();
    ending = ", policies in force";
  }
  if (parts.length > 1 && parts[0].toLowerCase() === "as") parts.splice(0, 1, "asset", "share");
  const text = parts.map((word) => words[word.toLowerCase()] ?? (isUpper(word) && !capitals ? word : word.toLowerCase())).join(" ");
  // `dpf_fund`: the vocabulary's word for `dpf` already ends in "fund".
  return sentence(text.replace(/\b(\w+) \1\b/g, "$1")) + ending;
}

/** A formula column or a setting in plain words: `reins_premiums` is Reinsurance premiums. */
export const readable = (name: string): string => names[name.toUpperCase()] ?? byWord(name);

function coreLabel(name: string): string {
  if (name in names) return names[name];
  const without = (group: string) => name.slice(group.length + 1);
  for (const group of ["CAPITAL_MODULE", "CAPITAL", "LIABILITY"])
    if (name.startsWith(`${group}_`)) return fill(groups[group], byWord(without(group)));
  const cut = name.indexOf("_");
  if (cut > 0 && cut < name.length - 1 && book.sections.includes(name.slice(0, cut))) return coreLabel(name.slice(cut + 1));
  for (const group of ["RI", "NB", "EXPECTED"])
    if (name.startsWith(`${group}_`)) return fill(groups[group], coreLabel(without(group)));
  for (const [ending, template] of Object.entries(book.endings)) {
    const rest = name.slice(0, -ending.length - 1);
    if (name.endsWith(`_${ending}`) && rest in names) return fill(template, names[rest]);
  }
  return byWord(name);
}

/** A result column in plain words, with its basis where the words do not say it:
 * `CASHFLOWS_NET_RESERVE_PP_RESERVING` is Net reserve per policy (reserving). */
export function columnLabel(name: string): string {
  const [head, ...rest] = name.split("__");
  const part = rest.join("__");
  let core = head.toUpperCase();
  let after = part ? `, ${part.replace(/_/g, " ").toLowerCase()}` : "";
  const change = CHANGES.find(([ending]) => core.endsWith(ending));
  if (change) {
    core = core.slice(0, -change[0].length);
    after = `, ${change[1]}${after}`;
  }
  const basis = core.match(/_(RESERVING|BE|MC)$/)?.[1];
  if (!basis) return coreLabel(core) + after;
  core = core.slice(0, -basis.length - 1);
  if (basis === "BE") core = core.replace(/^(CASHFLOWS_)BE_/, "$1");
  const text = coreLabel(core);
  const said = (book.bases as Record<string, string>)[basis];
  return (text.toLowerCase().includes(said) ? text : `${text} (${said})`) + after;
}

/** Units under the currency a run records: every amount is in $ unless the run says otherwise. */
export const inCurrency = (units: string, currency?: string | null): string => currency ? units.replace(/^\$/, () => currency) : units;

/** What a plain name shows on hover: the variable behind it, in capitals. */
export const variableHint = (name: string): string => `Variable: ${name.toUpperCase()}`;

/** A definition as prose: the code marks around its symbols are for the reference pages. */
export const prose = (text?: string | null): string => (text ?? "").replaceAll("`", "");
