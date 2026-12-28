import { ArrowRight, Check, Play } from "lucide-react";
import { useState } from "react";
import type { Proposal, ProposedChange } from "@/api/assistant";
import { Button, Input } from "@/components/ui";
import { cn, exact, fmtCell, fmtSeconds, shown } from "@/lib/format";
import { useAssistant, type Decision } from "@/store/assistant";

const DECIDED: Partial<Record<Decision, string>> = { approved: "You approved this", declined: "Left as it was", replaced: "Replaced by the one below", settled: "Decided earlier" };

const plain = (value: unknown) => (value === null || value === undefined || value === "" ? "Not set" : value === 0 ? "0" : typeof value === "number" ? fmtCell(value) : typeof value === "object" ? JSON.stringify(value) : String(value));

/** What typing changed: text stays text, and a number stays a number. */
export function typed(before: ProposedChange, text: string): ProposedChange {
  const was = typeof before.after === "number" || typeof before.before === "number";
  const number = Number(text.replace(/[,\s]/g, ""));
  return { ...before, after: was && text.trim() && Number.isFinite(number) ? number : text.trim() };
}

/** What would happen, before it does. Nothing runs until the person presses the first button. */
export function ProposalCard({ proposal, decision }: { proposal: Proposal; decision: Decision }) {
  const { decide, state } = useAssistant();
  const [edits, setEdits] = useState<Record<number, string> | null>(null);
  const busy = state === "asking";
  const open = decision === "open" || decision === "sending";
  const { estimate } = proposal;
  const cost = estimate && [estimate.seconds > 0 && `About ${fmtSeconds(Math.max(1, Math.round(estimate.seconds))).replace(".0 s", " s")}`, estimate.policies > 0 && `${estimate.policies.toLocaleString("en-GB")} policies`].filter(Boolean).join(" · ");
  const update = () => {
    const changes = proposal.changes.map((c, i) => (edits && i in edits ? typed(c, edits[i]) : c));
    setEdits(null);
    void decide(proposal.id, "edit", changes);
  };
  return (
    <section aria-label={`Proposal: ${proposal.title}`} className={cn("overflow-hidden rounded-xl border bg-surface", open ? "border-signal/60 shadow-[var(--shadow-2)]" : "border-border opacity-80")}>
      <div className="px-4 pt-3.5 pb-3">
        <h3 className="type-subhead">{proposal.title}</h3>
        {proposal.summary && <p className="type-small mt-0.5 text-text-2">{proposal.summary}</p>}
      </div>
      {proposal.changes.length > 0 && (
        <form id={`edit-${proposal.id}`} onSubmit={(event) => { event.preventDefault(); update(); }}>
          <ul className="divide-y divide-grid border-y border-grid bg-surface-2/40">
            {proposal.changes.map((c, i) => (
              <li key={i} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)] items-center gap-3 px-4 py-2" title={c.path}>
                <span className="type-small text-text-2">{c.label}</span>
                <span className="type-small flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5">
                  {/* What has no value before, such as a count of policies, is a fact and not a change. */}
                  {(c.before ?? null) !== null && (
                    <>
                      <span className="break-words text-text-2" title={exact(c.before)}><span className="sr-only">Before: </span>{plain(c.before)}</span>
                      <ArrowRight size={13} className="shrink-0 text-text-3" aria-hidden="true" />
                    </>
                  )}
                  {edits ? (
                    <Input className="h-8 min-w-20 flex-1" aria-label={`New value for ${c.label}`} value={edits[i] ?? shown(c.after)} autoFocus={i === 0} onChange={(event) => setEdits({ ...edits, [i]: event.target.value })} />
                  ) : (
                    <span className={cn("rounded px-1.5 font-semibold break-words", (c.before ?? null) !== null && JSON.stringify(c.before) !== JSON.stringify(c.after) && "bg-edit")} title={exact(c.after)}><span className="sr-only">After: </span>{plain(c.after)}</span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </form>
      )}
      <div className="flex flex-wrap items-center gap-2 px-4 py-3">
        {!open ? (
          <span className="type-small inline-flex items-center gap-1.5 text-text-2">{decision === "approved" && <Check size={14} className="text-pos" aria-hidden="true" />}{DECIDED[decision]}</span>
        ) : edits ? (
          <>
            <Button variant="primary" type="submit" form={`edit-${proposal.id}`} disabled={busy}>Update</Button>
            <Button variant="ghost" onClick={() => setEdits(null)}>Cancel</Button>
          </>
        ) : (
          <>
            <Button variant="primary" icon={<Play size={14} aria-hidden="true" />} busy={decision === "sending"} disabled={busy} onClick={() => void decide(proposal.id, "approve")}>{proposal.confirm_label || "Run it"}</Button>
            {proposal.changes.length > 0 && <Button disabled={busy} onClick={() => setEdits({})}>Change</Button>}
            <Button variant="ghost" disabled={busy} onClick={() => void decide(proposal.id, "decline")}>Not now</Button>
          </>
        )}
        {open && cost && <span className="type-caption ml-auto font-normal text-text-2">{cost}</span>}
      </div>
    </section>
  );
}
