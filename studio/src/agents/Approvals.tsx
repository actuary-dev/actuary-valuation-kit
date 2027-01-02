import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, CircleCheck, ClipboardCheck, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { ApiError } from "@/api/client";
import { Agentic, useApi, useApiQuery } from "@/agents/provider";
import type { AuditReport, Decision, Fields, Identity, Json, PendingInterrupt } from "@/agents/types";
import { AuditReportView } from "@/agents/Audit";
import { RunRefs } from "@/agents/Selection";
import { area, Button, Chip, DataBlock, Details, Empty, ErrorMessage, Field, FieldBlock, input, link, Notice, Panel, Status, Waiting, Working } from "@/agents/ui";
import { Who } from "@/agents/Who";
import { Prose } from "@/components/Prose";
import { cn } from "@/lib/format";
import { useOpen } from "@/shell/router";
import { answerBody } from "@/agents/lib/answer";
import { dateTime, number, titleCase } from "@/agents/lib/format";
import { decisionTitle, purposeName } from "@/agents/lib/names";
import { Go } from "@/agents/places";

/** Who may decide a card, by the rules the service itself applies. */
export const mayDecide = (identity: Identity, item: PendingInterrupt, owner?: string) =>
  item.required_role === "reviewer" || item.kind === "approve_override"
    ? identity.role === "reviewer" || identity.role === "admin"
    : identity.role !== "viewer" && (identity.role !== "requester" || !owner || owner === identity.user);

const actions: Record<Decision, string> = {
  choice: "Confirm", approve: "Approve", edit: "Submit the changed run", reject: "Reject",
  release: "Release answer", return_for_rework: "Return for rework",
};
const recorded: Record<Decision, string> = {
  choice: "Choice confirmed", approve: "Approved", edit: "Changed run submitted", reject: "Rejected",
  release: "Answer released", return_for_rework: "Returned for rework",
};
const kinds = {
  clarify_scope: "A choice about your question", approve_compute: "A run to approve",
  approve_override: "An assumption change to approve", release_answer: "An answer to release",
  job_running: "A run under way",
};
function object(value: unknown): Fields | undefined {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Fields : undefined;
}
function string(value: Json | undefined) { return typeof value === "string" ? value : undefined; }

/** One card's decision, from open to recorded. A recorded or closed card never offers buttons again. */
type DecisionForm =
  | { phase: "deciding"; problem?: string }
  | { phase: "editing"; spec: string; problem?: string }
  | { phase: "submitting"; decision: Decision }
  | { phase: "recorded"; decision: Decision }
  | { phase: "closed"; reason: string };

/** The service stamps a card each time it asks, so a repeated question opens afresh. */
export const cardKey = (item: PendingInterrupt) => `${item.interrupt_id} ${item.created_at}`;

export function ApprovalCard({ item, highlighted, owner, inline = false }: {
  item: PendingInterrupt; highlighted: boolean; owner?: string; inline?: boolean;
}) {
  const { api, identity, canSend } = useApi();
  const queryClient = useQueryClient();
  const { payload, kind } = item;
  const spec = payload.spec ?? payload.request ?? payload.proposed_spec;
  const interpretations = Array.isArray(payload.interpretations) ? payload.interpretations : [];
  const choices = interpretations.flatMap((raw): { value: string; label: string; detail?: string; preferred: boolean }[] => {
    if (typeof raw === "string") return [{ value: raw, label: raw, preferred: false }];
    const entry = object(raw);
    const label = string(entry?.label) ?? string(entry?.text) ?? string(entry?.interpretation) ?? string(entry?.choice);
    if (!label) return [];
    // The graph resolves a choice by the interpretation's key (agents/state.py Interpretation).
    const value = string(entry?.key) ?? string(entry?.id) ?? string(entry?.choice) ?? label;
    return [{ value, label, detail: string(entry?.description), preferred: entry?.default === true }];
  });
  const preferred = choices.find((option) => option.preferred)?.value;
  const [choice, setChoice] = useState(string(payload.default) ?? preferred ?? choices[0]?.value ?? "");
  const [freeText, setFreeText] = useState("");
  const [opening, setOpening] = useState("");
  const [closing, setClosing] = useState("");
  const valuationChoice = payload.run_role === "valuation";
  const [form, setForm] = useState<DecisionForm>({ phase: "deciding" });
  const [note, setNote] = useState("");
  const cost = object(payload.cost_estimate ?? payload.estimate ?? payload.cost);
  const audit = object(payload.audit_report ?? payload.audit);
  const standings = Object.entries(object(payload.run_standing) ?? {});
  const change = payload.assumption_diff ?? payload.diff ?? object(payload.override);
  const canDecide = mayDecide(identity, item, owner);
  const nothingToDecide = !item.allowed_decisions.length;
  function refresh() {
    for (const key of ["threads", "thread", "interrupts", "answers", "jobs"]) {
      void queryClient.invalidateQueries({ predicate: (query) => query.queryKey[1] === key });
    }
  }
  const outcome = useMutation({
    mutationFn: ({ decision, value }: { decision: Decision; value: Fields; from: DecisionForm }) => api.resume(item.thread_id,
      { interrupt_id: item.interrupt_id, decision, value, note: note.trim() || null }),
    onSuccess: (_summary, { decision }) => { setForm({ phase: "recorded", decision }); refresh(); },
    onError: (error, { from }) => {
      // 404 and 409: the thread is gone, or someone else decided first.
      if (error instanceof ApiError && [404, 409].includes(error.status)) {
        setForm({ phase: "closed", reason: error.message });
        refresh();
      } else setForm({ ...from, problem: error.message } as DecisionForm);
    },
  });
  function decide(decision: Decision) {
    if (!canSend || !canDecide || (form.phase !== "deciding" && form.phase !== "editing") ||
      !item.allowed_decisions.includes(decision)) return;
    const refuse = (problem: string) => setForm({ ...form, problem });
    let value: Fields = {};
    if (decision === "choice") {
      if (choice === "free-text" && valuationChoice) {
        const ids = [opening.trim(), closing.trim()];
        if (ids.some((id) => !id) || ids[0] === ids[1]) return refuse("Enter different opening and closing run IDs.");
        value = { opening_run_id: ids[0], closing_run_id: ids[1] };
      } else {
        const text = (choice === "free-text" ? freeText : choice).trim();
        if (!text) return refuse("Choose an interpretation or enter one.");
        value = { choice: text };
      }
    }
    if (decision === "edit") {
      if (form.phase !== "editing") return;
      try {
        const parsed = object(JSON.parse(form.spec));
        if (!parsed) throw new Error();
        value = { spec: parsed };
      } catch {
        return refuse("This is not valid JSON. Correct it and submit it again.");
      }
    }
    setForm({ phase: "submitting", decision });
    outcome.mutate({ decision, value, from: { ...form, problem: undefined } });
  }
  const decidable = form.phase === "deciding" || form.phase === "editing" || form.phase === "submitting";
  const busy = form.phase === "submitting";
  const options = (Object.keys(actions) as Decision[]).filter((key) => item.allowed_decisions.includes(key));
  return <Panel className={cn("approval-card", highlighted && "border-accent shadow-[0_0_0_1px_var(--accent)]")}>
    <div className="section-heading"><div className="line"><Chip tone="warn">{kinds[kind]}</Chip>
      <Chip>For a {kind === "approve_override" ? "reviewer" : item.required_role ?? "requester"}</Chip></div>
      {!inline && <Go className={link} page="ask" id={item.thread_id}>Open the question <ArrowUpRight size={14} aria-hidden="true" /></Go>}</div>
    <h2 className="type-title">{decisionTitle(item.title)}</h2>
    <div className="muted">{dateTime(item.created_at)}</div>
    {kind === "clarify_scope" && <fieldset className="choice-list" disabled={!canDecide || form.phase !== "deciding"}>
      <legend>Interpretation</legend>
      {choices.map((option) => <label key={option.value} className="choice"><input type="radio" name={item.interrupt_id}
        checked={choice === option.value} onChange={() => setChoice(option.value)} />
        <span>{option.label}{option.detail && <small>{option.detail}</small>}</span>
      </label>)}
      <label className="choice"><input type="radio" name={item.interrupt_id} checked={choice === "free-text"}
        onChange={() => setChoice("free-text")} />
        {valuationChoice ? "Enter a different valuation pair" : "Something else"}
      </label>
      {choice === "free-text" && (valuationChoice ? <>
        <Field label="Opening run ID"><input className={input} value={opening}
          onChange={(event) => setOpening(event.target.value)} /></Field>
        <Field label="Closing run ID"><input className={input} value={closing}
          onChange={(event) => setClosing(event.target.value)} /></Field>
      </> : <Field label="Scope"><input className={input} value={freeText}
        onChange={(event) => setFreeText(event.target.value)} /></Field>)}
    </fieldset>}
    {(kind === "approve_compute" || kind === "approve_override") && <div className="stack">
      {kind === "approve_override" && change && <div className="stack-small"><h3 className="type-subhead">What changes</h3><FieldBlock value={change} /></div>}
      <Details fields={[
        ["Purpose", purposeName(string(payload.purpose) ?? "") || null], ["Compute class", titleCase(string(cost?.compute_class) ?? string(payload.compute_class) ?? "") || null],
        ["Estimated time", typeof cost?.estimated_seconds === "number" ? `${number(cost.estimated_seconds, 1)} s` : null],
        ["Projections", typeof cost?.projections === "number" ? number(cost.projections) : null],
        ["Policy months", typeof cost?.policy_months === "number" ? number(cost.policy_months) : null],
        ["First use of a formula", typeof cost?.cold_compile_risk === "boolean" ? (cost.cold_compile_risk ? "Yes" : "No") : "Unavailable"],
        ["Assumption set", string(payload.assumption_set ?? payload.assumption_set_id)],
        ["Assumption approval", string(payload.assumption_approval)],
        ["SHA-256 of the run", string(payload.spec_sha256) && <code>{string(payload.spec_sha256)}</code>],
      ]} />
      {string(cost?.basis) && <details><summary>How the time was estimated</summary><p className="muted">{string(cost?.basis)}</p></details>}
      <div className="stack-small"><h3 className="type-subhead">{payload.spec_diff ? "Changes to the run" : "What will run"}</h3>
        <FieldBlock value={payload.spec_diff ?? (kind === "approve_compute" ? payload.diff : undefined) ?? spec ?? "The run is not described."} /></div>
      {kind === "approve_compute" && <div className="stack-small"><h3 className="type-subhead">Digests of the inputs</h3>
        <DataBlock value={payload.artefact_digests ?? payload.artifact_digests ?? "No digests were given."} /></div>}
    </div>}
    {kind === "approve_override" && <details><summary>The whole request, as recorded</summary><DataBlock value={payload} /></details>}
    {kind === "release_answer" && <div className="stack">
      {typeof payload.answer === "string" && <Prose text={answerBody(payload.answer)} className="max-w-[78ch]" />}
      {audit && Array.isArray(audit.checks) && <details className="inset">
        <summary>Audit report{typeof audit.verdict === "string" ? ` · ${titleCase(audit.verdict)}` : ""}</summary>
        <AuditReportView report={audit as unknown as AuditReport} showCaveats={typeof payload.answer !== "string"} />
      </details>}
      {standings.length > 0 && <div className="stack-small"><h3 className="type-subhead">Runs behind this answer</h3>
        <ul className="run-standing">{standings.map(([id, standing]) => <li key={id}>
          <RunRefs ids={[id]} /><Status value={String(standing)} /></li>)}</ul></div>}
      {!audit && <DataBlock value={payload} />}
    </div>}
    {nothingToDecide ? <p className="muted">No decision is needed. The thread continues when the job ends.</p> :
      form.phase === "recorded" ? <Notice tone="ok"><CircleCheck size={17} aria-hidden="true" />
        <span role="status">Decision recorded: {recorded[form.decision].toLowerCase()}. The thread continues from here.</span></Notice> :
      form.phase === "closed" ? <Notice><ShieldAlert size={17} aria-hidden="true" />
        <span role="status">{form.reason} This card closes when the list refreshes.</span></Notice> :
      !canDecide ? <Notice><ShieldAlert size={17} aria-hidden="true" />{kind === "approve_override" || item.required_role === "reviewer"
        ? (inline ? "A reviewer or an administrator can decide." : "A reviewer decides this. Change who you act as, if that is you.")
        : (inline || identity.role === "requester" ? "The person who asked, a reviewer or an administrator can decide."
          : "A viewer cannot decide. Change who you act as, if you may.")}</Notice> :
      decidable && <form className="stack decision-form" onSubmit={(event) => event.preventDefault()}>
        {form.phase === "editing" && <Field label="The run, as JSON"><textarea className={`${area} font-mono`} rows={8} value={form.spec}
          onChange={(event) => setForm({ phase: "editing", spec: event.target.value })} /></Field>}
        <Field label="Decision note (optional)"><input className={input} value={note} disabled={busy}
          onChange={(event) => setNote(event.target.value)} /></Field>
        <div className="line">
          {form.phase === "editing" ? <>
            <Button variant="primary" disabled={!canSend} onClick={() => decide("edit")}>{actions.edit}</Button>
            <Button variant="ghost" onClick={() => setForm({ phase: "deciding" })}>Cancel</Button>
          </> : options.map((decision) => decision === "edit" ?
            <Button key={decision} disabled={busy}
              onClick={() => setForm({ phase: "editing", spec: JSON.stringify(spec ?? {}, null, 2) })}>Change the run</Button> :
            <Button key={decision} variant={decision === "reject" ? "danger" :
              ["approve", "release", "choice"].includes(decision) ? "primary" : "secondary"}
              disabled={!canSend || busy} onClick={() => decide(decision)}>{actions[decision]}</Button>)}
        </div>
        {busy && <Working>Recording the decision</Working>}
        <ErrorMessage error={"problem" in form ? form.problem : undefined} />
      </form>}
  </Panel>;
}

/** Every decision that waits, the one the address names first. A tab of Operations. */
export function AgentDecisions() {
  const id = useOpen("decision") || undefined;
  return <Agentic><Approvals id={id} /></Agentic>;
}

export function Approvals({ id }: { id?: string }) {
  const pending = useApiQuery(["interrupts"], (api) => api.interrupts(), { refetchInterval: 10_000 });
  const threads = useApiQuery(["threads"], (api) => api.threads());
  const owners = new Map(threads.data?.map((thread) => [thread.thread_id, thread.user_id]));
  const items = [...(pending.data ?? [])].sort((a, b) => Number(b.interrupt_id === id) - Number(a.interrupt_id === id));
  return <>
    <div className="flex flex-wrap items-center gap-3"><p className="min-w-[min(100%,20rem)] flex-1 text-text-2">The agents ask before they start a long run, change an assumption or release an answer that a reviewer must see.</p><Who /></div>
    <ErrorMessage error={pending.error} retry={() => void pending.refetch()} />
    {pending.isPending && !pending.error && <Waiting>Loading the decisions</Waiting>}
    {id && pending.data && !items.some((item) => item.interrupt_id === id) && <Notice><ShieldAlert size={17} aria-hidden="true" /><span>That decision is no longer waiting. It was made, or its question has moved on.</span></Notice>}
    {pending.data && !items.length && <Panel><Empty title="Nothing waits for a decision" icon={ClipboardCheck}>A question to the agents that needs one shows it here.</Empty></Panel>}
    <div className="grid items-start gap-4 @4xl/main:grid-cols-2">{items.map((item) => <ApprovalCard key={cardKey(item)}
      item={item} highlighted={item.interrupt_id === id} owner={owners.get(item.thread_id)} />)}</div>
  </>;
}
