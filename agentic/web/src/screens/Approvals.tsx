import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, ClipboardCheck, ShieldAlert } from "lucide-react";
import { useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useApi, useApiQuery } from "@/api/provider";
import type { AuditReport, Decision, Fields, Json, PendingInterrupt } from "@/api/types";
import { AuditReportView } from "@/components/Audit";
import {
  Button, Chip, DataBlock, Details, Empty, ErrorMessage, Field, Notice, PageTitle, Panel, Table, Waiting,
} from "@/components/ui";
import { answerBody } from "@/lib/answer";
import { dateTime, number, titleCase } from "@/lib/format";
import { mayDecide } from "@/api/roles";
import { href } from "@/route";

const actions: Record<Decision, string> = {
  choice: "Confirm scope", approve: "Approve", edit: "Submit edited spec", reject: "Reject",
  release: "Release answer", return_for_rework: "Return for rework",
};
const kinds = {
  clarify_scope: "Scope clarification", approve_compute: "Compute approval",
  approve_override: "Assumption override", release_answer: "Answer release",
  job_running: "Job running",
};
function object(value: unknown): Fields | undefined {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Fields : undefined;
}
function string(value: Json | undefined) { return typeof value === "string" ? value : undefined; }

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
  const [edit, setEdit] = useState(false);
  const [specText, setSpecText] = useState(JSON.stringify(spec ?? {}, null, 2));
  const [note, setNote] = useState("");
  const [validation, setValidation] = useState<string>();
  const cost = object(payload.cost_estimate ?? payload.estimate ?? payload.cost);
  const audit = object(payload.audit_report ?? payload.audit);
  const canDecide = mayDecide(identity, item, owner);
  const outcome = useMutation({
    mutationFn: ({ decision, value }: { decision: Decision; value: Fields }) => api.resume(item.thread_id,
      { interrupt_id: item.interrupt_id, decision, value, note: note.trim() || null }),
    onSuccess: () => {
      for (const key of ["threads", "thread", "interrupts", "answers", "jobs"]) {
        void queryClient.invalidateQueries({ predicate: (query) => query.queryKey[3] === key });
      }
    },
  });
  function decide(decision: Decision) {
    if (!canSend || !canDecide || outcome.isPending || !item.allowed_decisions.includes(decision)) return;
    setValidation(undefined);
    let value: Fields = {};
    if (decision === "choice") {
      if (choice === "free-text" && valuationChoice) {
        const ids = [opening.trim(), closing.trim()];
        if (ids.some((id) => !id) || ids[0] === ids[1]) {
          setValidation("Enter different opening and closing run IDs.");
          return;
        }
        value = { opening_run_id: ids[0], closing_run_id: ids[1] };
      } else {
        const text = (choice === "free-text" ? freeText : choice).trim();
        if (!text) { setValidation("Choose an interpretation or enter one."); return; }
        value = { choice: text };
      }
    }
    if (decision === "edit") {
      try {
        const parsed = object(JSON.parse(specText));
        if (!parsed) throw new Error();
        value = { spec: parsed };
      } catch {
        setValidation("Enter a valid JSON object for the edited spec.");
        return;
      }
    }
    outcome.mutate({ decision, value });
  }
  const options = (Object.keys(actions) as Decision[]).filter((key) => item.allowed_decisions.includes(key));
  return <Panel className={`approval-card ${highlighted ? "selected-card" : ""}`}>
    <div className="section-heading"><div className="line"><Chip tone="warning">{kinds[kind]}</Chip>
      <Chip>{titleCase(kind === "approve_override" ? "reviewer" : item.required_role ?? "requester")}</Chip></div>
      {!inline && <a className="text-link" href={href("ask", item.thread_id)}>Thread <ArrowUpRight size={14} /></a>}</div>
    <h2>{item.title}</h2>
    <div className="muted">{dateTime(item.created_at)}</div>
    {kind === "clarify_scope" && <fieldset className="choice-list" disabled={!canDecide}>
      <legend>Interpretation</legend>
      {choices.map((option) => <label key={option.value} className="choice"><input type="radio" name={item.interrupt_id}
        checked={choice === option.value} onChange={() => setChoice(option.value)} />
        <span>{option.label}{option.detail && <small>{option.detail}</small>}</span>
      </label>)}
      <label className="choice"><input type="radio" name={item.interrupt_id} checked={choice === "free-text"}
        onChange={() => setChoice("free-text")} />
        {valuationChoice ? "Enter a different valuation pair" : "Enter a different scope"}
      </label>
      {choice === "free-text" && (valuationChoice ? <>
        <Field label="Opening run ID"><input className="input" value={opening}
          onChange={(event) => setOpening(event.target.value)} /></Field>
        <Field label="Closing run ID"><input className="input" value={closing}
          onChange={(event) => setClosing(event.target.value)} /></Field>
      </> : <Field label="Scope"><input className="input" value={freeText}
        onChange={(event) => setFreeText(event.target.value)} /></Field>)}
    </fieldset>}
    {kind === "approve_compute" && <div className="stack">
      <Details fields={[
        ["Purpose", string(payload.purpose)], ["Compute class", string(cost?.compute_class) ?? string(payload.compute_class)],
        ["Estimated cost", typeof cost?.estimated_seconds === "number" ? `${number(cost.estimated_seconds, 1)} s` : null],
        ["Projections", typeof cost?.projections === "number" ? number(cost.projections) : null],
        ["Policy months", typeof cost?.policy_months === "number" ? number(cost.policy_months) : null],
        ["Cold-compile risk", typeof cost?.cold_compile_risk === "boolean" ? (cost.cold_compile_risk ? "Yes" : "No") : "Unavailable"],
        ["Estimate basis", string(cost?.basis)], ["Assumption set", string(payload.assumption_set ?? payload.assumption_set_id)],
        ["Assumption approval", string(payload.assumption_approval)],
        ["Spec SHA-256", string(payload.spec_sha256)],
      ]} />
      <div className="stack-small"><h3>Spec diff</h3>
        <DataBlock value={payload.spec_diff ?? payload.diff ?? spec ?? "No spec diff supplied."} /></div>
      <div className="stack-small"><h3>Artefact digests</h3>
        <DataBlock value={payload.artefact_digests ?? payload.artifact_digests ?? "No artefact digests supplied."} /></div>
    </div>}
    {kind === "approve_override" && <div className="stack-small"><h3>Assumption diff</h3>
      <DataBlock value={payload.assumption_diff ?? payload.diff ?? payload} /></div>}
    {kind === "release_answer" && <div className="stack">
      {typeof payload.answer === "string" && <div className="answer-markdown"><Markdown skipHtml remarkPlugins={[remarkGfm]}
        components={{ a: ({ children }) => <>{children}</>, img: () => null,
          table: ({ children }) => <Table label="Answer preview table">{children}</Table>,
        }}>{answerBody(payload.answer)}</Markdown></div>}
      {audit && Array.isArray(audit.checks) && <details className="inset">
        <summary>Audit report{typeof audit.verdict === "string" ? ` · ${titleCase(audit.verdict)}` : ""}</summary>
        <AuditReportView report={audit as unknown as AuditReport} showCaveats={typeof payload.answer !== "string"} />
      </details>}
      {!audit && <DataBlock value={payload} />}
    </div>}
    {!canDecide ? <Notice><ShieldAlert size={17} />{kind === "approve_override" || item.required_role === "reviewer"
      ? (inline ? "A reviewer or admin can decide." : "Switch to the reviewer role to make this decision.")
      : (inline ? "The person who asked, a reviewer or an admin can decide."
        : "Switch to a requester or reviewer to make this decision.")}</Notice> :
      <form className="stack" onSubmit={(event) => event.preventDefault()}>
        {edit && <Field label="Edited run spec (JSON)"><textarea className="input mono" rows={8} value={specText}
          onChange={(event) => setSpecText(event.target.value)} /></Field>}
        <Field label="Decision note"><input className="input" value={note} onChange={(event) => setNote(event.target.value)} /></Field>
        <div className="line">
          {options.map((decision) => decision === "edit" && !edit ?
            <Button key={decision} onClick={() => setEdit(true)} disabled={outcome.isPending}>Edit spec</Button> :
            <Button key={decision} tone={decision === "reject" ? "danger" :
              ["approve", "release", "choice", "edit"].includes(decision) ? "primary" : "plain"}
              disabled={!canSend || outcome.isPending} onClick={() => decide(decision)}>{actions[decision]}</Button>)}
          {edit && <Button tone="ghost" onClick={() => setEdit(false)}>Cancel edit</Button>}
        </div>
        {outcome.isPending && <Waiting>Submitting decision…</Waiting>}
        <ErrorMessage error={outcome.error ?? validation} />
      </form>}
  </Panel>;
}

export function Approvals({ id }: { id?: string }) {
  const pending = useApiQuery(["interrupts"], (api) => api.interrupts(), { refetchInterval: 10_000 });
  const items = pending.data ?? [];
  const ordered = id ? [...items.filter((item) => item.interrupt_id === id), ...items.filter((item) => item.interrupt_id !== id)] : items;
  return <div className="page">
    <PageTitle title="Approvals">Resolve scope, review compute and overrides, and release answers.</PageTitle>
    <ErrorMessage error={pending.error} />
    {pending.isPending && <Waiting />}
    {pending.isSuccess && !items.length && <Panel><Empty title="Inbox clear">There are no pending decisions.</Empty></Panel>}
    <div className="approval-grid">{ordered.map((item) => <ApprovalCard key={item.interrupt_id}
      item={item} highlighted={item.interrupt_id === id} />)}</div>
    {!pending.isPending && items.length > 0 && <div className="line muted"><ClipboardCheck size={16} />Decisions are recorded against their thread.</div>}
  </div>;
}
