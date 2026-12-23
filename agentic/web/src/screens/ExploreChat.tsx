import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, GitBranch, Plus, Send } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { useApi } from "@/api/provider";
import type { AskRequest, RunSelection, AnswerRecord, EvidenceItem, ThreadEvent, ThreadSummary, ThreadView } from "@/api/types";
import { suggestions } from "@/api/walkthroughs";
import { AuditReportView } from "@/components/Audit";
import { AnswerRuns } from "@/components/Selection";
import { AnswerText } from "@/components/Evidence";
import { Button, Chip, ErrorMessage, Panel, Select, Status, Waiting } from "@/components/ui";
import { conversation, equivalentFigure, fields, phaseNames, releasedBridge, turnActivity } from "@/lib/explorer";
import { number, titleCase } from "@/lib/format";
import { go, href } from "@/route";
import { ApprovalCard } from "./Approvals";

const defaultBudget = 40; // Per-question budget in agents/runtime.py and plan §8.4.
export type FigureSelection = {
  id: string; item?: EvidenceItem; thread?: string; record?: AnswerRecord;
  product?: string; basis?: string; measure?: string; column?: string | null; runs?: string[];
};

function useActivity(thread: string | undefined, status: ThreadSummary["status"] | undefined) {
  const { api, mode, identity, canSend } = useApi();
  const cache = useQueryClient();
  const [snapshot, setSnapshot] = useState<{ thread?: string; events: ThreadEvent[]; error?: unknown }>({ events: [] });
  useEffect(() => {
    if (!thread || !canSend) return;
    const abort = new AbortController();
    const prefix = [mode, identity.user, identity.role];
    function add(events: ThreadEvent[]) {
      if (abort.signal.aborted) return;
      setSnapshot((previous) => {
        const sequence = new Map((previous.thread === thread ? previous.events : []).map((event) => [event.seq, event]));
        events.forEach((event) => sequence.set(event.seq, event));
        return { thread, events: [...sequence.values()].sort((a, b) => a.seq - b.seq) };
      });
    }
    async function listen() {
      const saved = await api.events(thread!);
      add(saved);
      if ((status !== "running" && status !== "awaiting_human") || abort.signal.aborted) return;
      await api.stream(thread!, {
        signal: abort.signal, after: saved.at(-1)?.seq ?? 0,
        onEvent(event) {
          add([event]);
          if (["audit", "answer", "error", "interrupt", "job", "plan", "scope", "status"].includes(event.kind)) {
            void cache.invalidateQueries({ queryKey: [...prefix, "thread", thread] });
          }
          if (event.kind === "answer" || event.kind === "status") {
            for (const key of ["threads", "answers", "runs", "explorer"]) {
              void cache.invalidateQueries({ queryKey: [...prefix, key] });
            }
          }
        },
      });
    }
    void listen().catch((error: unknown) => {
      if (!abort.signal.aborted) setSnapshot((prior) => ({
        thread, events: prior.thread === thread ? prior.events : [], error,
      }));
    });
    return () => abort.abort();
  }, [api, cache, canSend, identity.role, identity.user, mode, status, thread]);
  return snapshot.thread === thread ? snapshot : { events: [] };
}

function Jobs({ activity, view }: {
  activity?: ReturnType<typeof turnActivity>[number]; view?: ThreadView;
}) {
  const jobs = new Map(Array.from(activity?.jobs.values() ?? [], (job) =>
    [String(job.job_id ?? job.request_id), job]));
  for (const job of view?.jobs ?? []) {
    const event = jobs.get(job.job_id);
    jobs.set(job.job_id, {
      ...event, job_id: job.job_id, state: event?.state ?? job.state,
      stage: event?.stage ?? job.stage, elapsed_seconds: event?.elapsed_seconds ?? job.elapsed_seconds,
      estimate_seconds: job.estimate_seconds ?? event?.estimate_seconds ?? null,
      error: job.error ?? null,
    });
  }
  if (!jobs.size) return null;
  return <ul className="explorer-jobs">
    {[...jobs].map(([key, job]) => {
      const done = job.state === "completed";
      const elapsed = typeof job.elapsed_seconds === "number" ? job.elapsed_seconds : undefined;
      const estimate = typeof job.estimate_seconds === "number" ? job.estimate_seconds : undefined;
      return <li key={key}><div className="line"><strong>{String(job.job_id ?? "Requested job")}</strong>
        <Status value={String(job.stage ?? job.state ?? job.status ?? "requested")} /></div>
        <div className="muted">{elapsed !== undefined && `${number(elapsed, 1)} s elapsed · `}
          {estimate !== undefined ? `${number(estimate, 1)} s estimated` : "Estimate unavailable"}</div>
        {(done || job.state === "running" || job.state === "compiling") && <progress
          aria-label={done ? "Job completed" : "Job in progress"} value={done ? 1 : undefined} max={1} />}
        {typeof job.error === "string" && <p>{job.error}</p>}
      </li>;
    })}
  </ul>;
}

function Orchestration({ activity, view, record }: {
  activity?: ReturnType<typeof turnActivity>[number]; view?: ThreadView; record?: AnswerRecord;
}) {
  const audit = record?.audit ?? view?.audit;
  const count = record?.extra?.tool_calls ?? activity?.calls;
  const budget = activity?.events[0]?.payload?.tool_call_budget ?? defaultBudget;
  const pending = view?.pending?.length ? view.pending : [];
  return <section className="explorer-trace" aria-label="Orchestration">
    <div className="section-heading"><h3><GitBranch size={15} /> Orchestration</h3>
      {typeof count === "number" && <Chip>{count} / {String(budget)} tool calls</Chip>}</div>
    <ol className="explorer-phases" aria-label="Graph steps">
      {phaseNames.map((phase) => {
        const state = pending.length && phase === "Approval" ? "waiting" :
          phase === "Audit" && audit ? "done" :
          phase === "Release" && record?.status === "answered" ? "done" :
          activity?.phases.get(phase) ?? (view?.summary.status === "running" ? "queued" : "skipped");
        return <li key={phase} data-phase={state}><span aria-hidden="true" />{phase}
          <span className="sr-only"> {titleCase(state)}</span></li>;
      })}
    </ol>
    {!!activity?.tasks.size && <div className="line" aria-label="Specialist activity">
      {[...activity.tasks].map(([id, task]) =>
        <Chip key={id} tone={task.state === "running" ? "teal" : "neutral"}>
          {titleCase(task.agent)} · {titleCase(task.state)}</Chip>)}
    </div>}
    <Jobs activity={activity} view={view} />
    {pending.map((item) => <ApprovalCard key={item.interrupt_id} item={item} highlighted
      inline owner={view?.summary.user_id} />)}
    {audit && <details className="explorer-audit">
      <summary><span>Audit A1–A10</span><Status value={audit.verdict} /></summary>
      <AuditReportView report={audit} />
    </details>}
  </section>;
}

function Composer({ thread, view, form }: {
  thread?: string; view?: ThreadView; form: {
    text: string; set: (text: string) => void; ref: React.RefObject<HTMLTextAreaElement>;
    selection?: RunSelection; blocked: boolean; sending: boolean; scope: React.ReactNode; beginSubmit: () => { accepted: () => boolean; refused: () => void };
  };
}) {
  const { api, identity, canSend } = useApi();
  const cache = useQueryClient();
  const id = useId();
  const [external, setExternal] = useState(false);
  const ask = useMutation({
    mutationFn: ({ request }: { request: AskRequest; draft: ReturnType<typeof form.beginSubmit>; origin: string }) =>
      api.ask(request),
    onError: (_error, { draft }) => draft.refused(),
    // Here and not in the submit handler: a call's own callbacks are dropped once the composer has closed.
    onSuccess(summary, { draft, origin }) {
      if (draft.accepted() && window.location.hash === origin) {
        setExternal(false);
        go("explore", summary.thread_id);
      }
      for (const key of ["threads", "thread", "answers"]) {
        void cache.invalidateQueries({ predicate: (query) => query.queryKey[3] === key });
      }
    },
  });
  const pending = ask.isPending || form.sending;
  const unavailable = !canSend || identity.role === "viewer" || Boolean(thread && (!view ||
    ["awaiting_human", "running"].includes(view.summary.status)));
  return <form className="explorer-composer" onSubmit={(event) => {
    event.preventDefault();
    if (unavailable || form.blocked || pending || form.text.trim().length < 3) return;
    const request: AskRequest = { question: form.text.trim(), thread_id: thread,
      tags: external ? ["external"] : [], selection: form.selection };
    ask.mutate({ request, draft: form.beginSubmit(), origin: window.location.hash });
  }}>
    {!thread && <div className="suggestions" aria-label="Suggested questions">
      {suggestions.map((question) => <button type="button" key={question}
        onClick={() => { form.set(question); form.ref.current?.focus(); }} disabled={identity.role === "viewer"}>
        <ArrowUpRight size={15} aria-hidden="true" />{question}
      </button>)}
    </div>}
    <label htmlFor={id}>{thread ? "Continue this thread" : "Ask a valuation question"}</label>
    {form.scope}
    <textarea ref={form.ref} id={id} className="input" value={form.text} rows={3}
      placeholder="Ask about a valuation, movement or sensitivity…" maxLength={2000}
      onChange={(event) => form.set(event.target.value)} readOnly={identity.role === "viewer"} />
    <div className="section-heading">
      <label className="checkbox"><input type="checkbox" checked={external} disabled={identity.role === "viewer"}
        onChange={(event) => setExternal(event.target.checked)} />External release review</label>
      <Button type="submit" tone="primary" disabled={unavailable || form.blocked || pending || form.text.trim().length < 3}>
        <Send size={15} />{pending ? "Submitting…" : "Ask"}
      </Button>
    </div>
    {identity.role === "viewer" && <p className="muted">Switch roles to ask a question.</p>}
    <ErrorMessage error={ask.error} />
  </form>;
}

export function ExploreChat({ threads, thread, view, answers, form, active, onFigure, onChart }: {
  threads: ThreadSummary[]; thread?: string; view?: ThreadView; answers: AnswerRecord[];
  form: React.ComponentProps<typeof Composer>["form"]; active?: FigureSelection;
  onFigure: (selection: FigureSelection) => void;
  onChart: (record: AnswerRecord, evidence?: EvidenceItem[]) => void;
}) {
  const activity = useActivity(thread, view?.summary.status);
  const history = conversation(thread, answers, view?.answer);
  const turns = turnActivity(activity.events);
  const live = view && (!view.answer || view.summary.status === "running" || view.summary.status === "awaiting_human");
  const latest = useRef<HTMLElement>(null);
  useEffect(() => {
    if (latest.current?.parentElement) latest.current.parentElement.scrollTop = latest.current.offsetTop;
  }, [view?.answer?.answer_id, thread]);
  const scope = fields(view?.scope);
  const product = Array.isArray(scope?.products) && typeof scope.products[0] === "string" ? scope.products[0] : undefined;
  return <Panel className="explorer-chat">
    <div className="explorer-chat-head">
      <div className="section-heading"><h2>Conversation</h2>
        <a className="button" href={href("explore", "new")}><Plus size={16} />New thread</a>
      </div>
      <Select aria-label="Threads" value={thread ?? ""} onChange={(event) => {
        go("explore", event.target.value || "new");
      }}>
        <option value="">Select a thread</option>
        {thread && !threads.some((row) => row.thread_id === thread) && <option value={thread}>{view?.summary.question ?? "Current thread"}</option>}
        {threads.map((row) => <option key={row.thread_id} value={row.thread_id}>{row.question}</option>)}
      </Select>
    </div>
    <ErrorMessage error={activity.error} />
    {thread && <div className="explorer-conversation" role="region" tabIndex={0} aria-label="Conversation turns">
      {!view && !history.length && <Waiting>Loading conversation…</Waiting>}
      {history.map((record, index) => {
        const current = record.answer_id === view?.answer?.answer_id && !live;
        const trace = turns.find((turn) => turn.answerId === record.answer_id) ?? turns[index];
        const evidence = current ? view?.evidence : undefined;
        const released = evidence?.filter((item) => record.evidence_ids.includes(item.evidence_id));
        const chart = record.extra?.aoc_waterfall || released?.some((item) =>
          /(?:crossbasis\.bridge|sensitivity\.directional)$/.test(item.provenance.function ?? ""));
        return <article className="explorer-turn" key={record.answer_id}
          ref={!live && index === history.length - 1 ? latest : undefined}>
          <p className="explorer-question">{record.question}</p>
          {record.extra?.selection && <AnswerRuns selection={record.extra.selection} />}
          <Orchestration activity={trace} record={record} view={current ? view : undefined} />
          {record.status !== "answered" && <div className="line"><Status value={record.status} /></div>}
          <AnswerText record={record} evidence={evidence} onEvidence={(id, item) =>
            onFigure({ id, item, thread, record, product })} activeEvidence={(id, item) =>
            id === active?.id || Boolean(item && active?.item && equivalentFigure(item, active.item))} />
          {record.status === "answered" && (chart || record.evidence_ids.length > 0) &&
            <Button onClick={() => {
              // The audited AoC is embedded in the record and its residual may be in the thread.
              const retained = evidence ?? [];
              const residual = retained.filter((item) => item.filters?.step === "Unexplained");
              const figures = [...(released ?? []), ...releasedBridge(record, retained), ...residual];
              onChart(record, chart && figures.length ? [...new Map(figures.map((item) => [item.evidence_id, item])).values()] : undefined);
            }}>{chart ? "Pin answer chart" : "Pin answer"}</Button>}
        </article>;
      })}
      {live && <article className="explorer-turn" ref={latest}>
        <p className="explorer-question">{view.summary.question}</p>
        <Orchestration activity={turns.at(-1)} view={view} />
        {view.summary.status === "running" && <Waiting>Gathering evidence…</Waiting>}
        {["failed", "refused", "insufficient_evidence"].includes(view.summary.status) &&
          <p role="status"><strong>The requested result could not be verified.</strong>{" "}
            {turns.at(-1)?.events.filter((event) => event.kind === "error").at(-1)?.message ?? "This turn has no released answer."}</p>}
      </article>}
    </div>}
    <Composer key={thread ?? "new"} thread={thread} view={view} form={form} />
  </Panel>;
}
