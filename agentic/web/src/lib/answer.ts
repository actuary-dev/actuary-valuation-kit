/** Link authoritative renderer output to its retained draft and appendix (plan §8.6). */
import type { AnswerRecord } from "@/api/types";

export function answerBody(markdown: string) {
  return markdown.split(/^### (?:Citations|Evidence appendix)\s*$/m, 1)[0].trimEnd();
}
// `:abs` prints the magnitude after a direction word; the appendix row carries the same text.
const token = /\{\{E:(ev_[0-9a-f]{12})\|(?:money|money_k|money_m|pct|bp|ratio|number|count|raw)(?::abs)?\}\}|\[\[C:ps_[0-9a-f]{12}\]\]/g;
const literal = (value: string) => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

export function linkAnswer(record: AnswerRecord) {
  const rendered = answerBody(record.markdown);
  const caveats = record.audit?.caveats ?? record.draft?.caveats ?? [];
  let template = record.draft?.markdown ?? "";
  if (template && caveats.length) template += "\n\n### Caveats\n\n" + caveats.map((note) => `- ${note}`).join("\n");
  template = template.trimEnd();
  const tokens = [...template.matchAll(token)];
  let last = 0;
  let pattern = "^";
  for (const match of tokens) {
    pattern += literal(template.slice(last, match.index));
    const amounts = record.appendix.filter((row) => row.evidence_id === match[1]).map((row) => literal(row.formatted));
    pattern += match[1] ? `(${amounts.length ? amounts.join("|") : "(?!)"})` : "(\\[\\d+\\])";
    last = match.index + match[0].length;
  }
  pattern += literal(template.slice(last)) + "$";
  const aligned = tokens.length > 0 ? new RegExp(pattern, "d").exec(rendered) : null;
  if (aligned?.indices) {
    let markdown = rendered;
    for (let index = tokens.length - 1; index >= 0; index--) {
      const [start, end] = aligned.indices[index + 1];
      const label = rendered.slice(start, end);
      const link = tokens[index][1] ? `[${label}](#evidence-${tokens[index][1]})` :
        `[\\[${label.slice(1, -1)}\\]](#citation-${label.slice(1, -1)})`;
      markdown = markdown.slice(0, start) + link + markdown.slice(end);
    }
    return { markdown, aligned: true };
  }

  // Legacy answer records can lack a retained draft. Keep their rendered text intact
  // and attach only unambiguous appendix values outside citation references.
  const byValue = new Map<string, Set<string>>();
  for (const row of record.appendix) {
    if (!row.formatted) continue;
    const ids = byValue.get(row.formatted) ?? new Set<string>();
    ids.add(row.evidence_id);
    byValue.set(row.formatted, ids);
  }
  const values = [...byValue.keys()].filter((value) => byValue.get(value)?.size === 1).sort((a, b) => b.length - a.length);
  const text = values.length ? rendered.replace(new RegExp(
    `\\[\\d+\\]|(?<![\\w.,+−-])(?:${values.map(literal).join("|")})(?!\\w|[.,]\\d)`, "g",
  ), (value) => {
    if (/^\[\d+\]$/.test(value)) return value;
    const id = byValue.get(value)?.values().next().value;
    return id ? `[${value}](#evidence-${id})` : value;
  }) : rendered;
  return {
    markdown: text.replace(/\[(\d+)\](?!\()/g, "[\\[$1\\]](#citation-$1)"),
    aligned: false,
  };
}
