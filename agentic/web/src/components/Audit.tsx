import { Check, CircleMinus, ShieldCheck, X } from "lucide-react";
import type { AuditReport, CheckId } from "@/api/types";
import { Chip, Empty, Status } from "./ui";

const checks: ReadonlyArray<readonly [CheckId, string]> = [
  ["A1", "Placeholder completeness"], ["A2", "Evidence existence"], ["A3", "Provenance integrity"],
  ["A4", "Recomputation"], ["A5", "Semantic consistency"], ["A6", "Reproduction"],
  ["A7", "Closure"], ["A8", "Comparability"], ["A9", "Scope and privacy"], ["A10", "Citations"],
  ["critic", "Reasoning review"],
];

export function Highlight({ text, tokens }: { text: string; tokens: string[] }) {
  const ranges: [number, number][] = [];
  for (const token of tokens.filter(Boolean)) {
    let cursor = text.indexOf(token);
    while (cursor >= 0) {
      ranges.push([cursor, cursor + token.length]);
      cursor = text.indexOf(token, cursor + token.length);
    }
  }
  ranges.sort(([a], [b]) => a - b);
  const merged: [number, number][] = [];
  for (const [start, end] of ranges) {
    const previous = merged.at(-1);
    if (previous && start <= previous[1]) previous[1] = Math.max(end, previous[1]);
    else merged.push([start, end]);
  }
  let cursor = 0;
  return <>{merged.map(([start, end]) => {
    const before = text.slice(cursor, start);
    cursor = end;
    return <span key={start}>{before}<mark>{text.slice(start, end)}</mark></span>;
  })}{text.slice(cursor)}</>;
}

export function AuditReportView({ report, draft, showCaveats = true, pending = false }: {
  report?: AuditReport | null; draft?: string; showCaveats?: boolean; pending?: boolean;
}) {
  if (!report) return pending ?
    <Empty title="Audit pending" icon={ShieldCheck}>The report appears when verification completes.</Empty> :
    <Empty title="No audit report" icon={ShieldCheck}>This turn ended before the audit ran.</Empty>;
  const offenders = report.checks.flatMap((check) => check.offending ?? []);
  return <div className="stack">
    <div className="line"><Status value={report.verdict} />{report.attempt != null && <Chip>Attempt {report.attempt}</Chip>}</div>
    {showCaveats && Boolean(report.caveats?.length) && <ul className="caveat-list">{report.caveats?.map((caveat) =>
      <li key={caveat}><Highlight text={caveat} tokens={offenders} /></li>)}</ul>}
    <ol className="audit-checks">
      {checks.map(([id, label]) => {
        const result = report.checks.find((item) => item.check === id);
        const skipped = !result || (id === "critic" && report.verdict === "fail" && /^skipped/i.test(result.detail));
        const Icon = skipped ? CircleMinus : result.passed ? Check : X;
        return <li key={id}>
          <span className={`audit-icon ${skipped ? "neutral" : result.passed ? "positive" : "negative"}`}><Icon size={15} /></span>
          <div className="stack-small"><div className="line"><code>{id === "critic" ? "Critic" : id}</code><strong>{label}</strong></div>
            <div className="muted"><Highlight text={result?.detail ?? "No result recorded."} tokens={result?.offending ?? []} /></div>
            {!!result?.offending?.length && <div className="line" aria-label="Offending tokens">
              {result.offending.map((token, index) => <mark key={`${token}-${index}`}>{token}</mark>)}</div>}
          </div>
          <span className="sr-only">{skipped ? "Skipped" : result.passed ? "Passed" : "Failed"}</span>
        </li>;
      })}
    </ol>
    {draft && offenders.length > 0 && <div className="stack-small">
      <h3>Draft under review</h3><pre className="data-block"><Highlight text={draft} tokens={offenders} /></pre>
    </div>}
  </div>;
}
