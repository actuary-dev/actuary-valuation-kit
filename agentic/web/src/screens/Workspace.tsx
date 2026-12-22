import {
  Activity, ArrowDown, ArrowRight, ArrowUpRight, BookOpen, CheckCircle2, ChevronRight, CircleDot,
  ClipboardCheck, Clock3, FileCheck2, Fingerprint, GitBranch, Layers3, ListTree, MessageSquareText,
  Plus, Search, Send, ShieldCheck, Workflow, Wrench,
} from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { useApi, useApiQuery } from "@/api/provider";
import type { AskRequest, EventKind, Plan, TaskResult, ThreadEvent, ThreadSummary, ThreadView } from "@/api/types";
import { AuditReportView } from "@/components/Audit";
import { Selection } from "@/components/Selection";
import { answerPair } from "@/lib/selection";
import { useDraft } from "@/lib/useDraft";
import { AnswerText } from "@/components/Evidence";
import { WaterfallView, readWaterfall } from "@/components/Waterfall";
import { Button, Chip, Empty, ErrorMessage, Notice, PageTitle, Panel, Status, Waiting } from "@/components/ui";
import { dateTime, eventTime, titleCase } from "@/lib/format";
import { suggestions } from "@/api/walkthroughs";
import { go, href } from "@/route";

const icons: Record<EventKind, typeof Activity> = {
  status: CircleDot, node_started: Workflow, node_finished: CheckCircle2, scope: Search,
  plan: ListTree, tool_call: Wrench, tool_result: BookOpen, evidence: Fingerprint,
  finding: Layers3, job: Activity, interrupt: ClipboardCheck, audit: ShieldCheck,
  draft: FileCheck2, answer: CheckCircle2, error: Activity,
};
const tabs = [
  { id: "answer", label: "Answer", icon: FileCheck2 },
  { id: "plan", label: "Task plan", icon: GitBranch },
  { id: "audit", label: "Audit", icon: ShieldCheck },
] as const;
type Tab = typeof tabs[number]["id"];

function isActive(status?: ThreadSummary["status"]) {
  return status === "running" || status === "awaiting_human";
}

function useEvents(id?: string, active = false) {
  const { api, mode, identity, canSend } = useApi();
  const client = useQueryClient();
  const [state, setState] = useState("connecting");
  const [events, setEvents] = useState<ThreadEvent[]>([]);
  const [error, setError] = useState<unknown>();
  useEffect(() => {
    if (!canSend) return;
    setError(undefined);
    setState(active ? "connecting" : "recorded");
    if (!id) return;
    let disposed = false;
    const abort = new AbortController();
    if (!active) {
      void api.events(id).then((items) => { if (!disposed) setEvents(items); },
        (reason: unknown) => { if (!disposed) setError(reason); });
      return () => { disposed = true; };
    }
    const prefix = [mode, identity.user, identity.role];
    void api.stream(id, {
      signal: abort.signal, after: 0, onState: setState,
      onEvent(event) {
        if (event.thread_id !== id) return;
        setEvents((previous) => previous.some(({ seq }) => seq === event.seq) ? previous : [...previous, event]);
        void client.invalidateQueries({ queryKey: [...prefix, "thread", id] });
        if (["answer", "interrupt", "status", "error", "job"].includes(event.kind)) {
          for (const key of ["threads", "interrupts", "answers", "jobs"]) {
            void client.invalidateQueries({ queryKey: [...prefix, key] });
          }
        }
      },
    }).catch((reason: unknown) => { if (!abort.signal.aborted) setError(reason); });
    return () => abort.abort();
  }, [api, id, active, client, canSend, identity.user, identity.role, mode]);
  return { events, state, error };
}

function Timeline({ id, active }: { id: string; active: boolean }) {
  const { events, error, state } = useEvents(id, active);
  return <Panel className="timeline-panel">
    <div className="panel-head">
      <div><Activity size={17} /><h2>Activity</h2></div>
      <Chip tone={state === "connected" ? "teal" : "neutral"}><span className="status-dot" />
        {state === "connected" ? "Live" : titleCase(state)}</Chip>
    </div>
    <ErrorMessage error={error} />
    <ol className="timeline" aria-label="Thread activity" aria-live={active ? "polite" : "off"}>
      {events.map((event) => {
        const Icon = icons[event.kind];
        const detail = event.payload?.detail;
        return <li key={event.seq}>
          <div className={`event-icon ${event.kind === "answer" ? "teal" : ""}`}><Icon size={14} /></div>
          <div className="event-copy"><time dateTime={event.at}>{eventTime(event.at)}</time>
            <strong>{event.message}</strong>
            {typeof detail === "string" ? <p>{detail}</p> : event.node && <p>{titleCase(event.node)}</p>}
            {event.payload && Object.keys(event.payload).some((key) => key !== "detail") &&
              <details><summary>Event details</summary><pre className="data-block">{JSON.stringify(event.payload, null, 2)}</pre></details>}
          </div>
        </li>;
      })}
    </ol>
    {!events.length && !error && <p className="timeline-empty">Waiting for activity…</p>}
  </Panel>;
}

function TaskGraph({ plan, results = [] }: { plan: Plan; results?: TaskResult[] }) {
  const depths = new Map<string, number>();
  const tasks = new Map(plan.tasks.map((task) => [task.id, task]));
  function level(id: string, branch = new Set<string>()): number {
    const cached = depths.get(id);
    if (cached !== undefined) return cached;
    const task = tasks.get(id);
    if (!task || branch.has(id)) return 0;
    const path = new Set([...branch, id]);
    const parents = (task.depends_on ?? []).filter((parent) => tasks.has(parent));
    const depth = parents.length ? 1 + Math.max(...parents.map((parent) => level(parent, path))) : 0;
    depths.set(id, depth);
    return depth;
  }
  plan.tasks.forEach((task) => level(task.id));
  const layers = [...new Set(depths.values())].sort((a, b) => a - b);
  return <div className="stack">
    <p className="muted">{plan.interpretation}</p>
    <div className="task-graph" aria-label="Task dependency graph">
      {layers.map((depth, layerIndex) => <div key={depth} className="task-layer">
        {layerIndex > 0 && <div className="graph-arrow"><ArrowDown size={17} aria-hidden="true" /></div>}
        <div className="task-row">{plan.tasks.filter((task) => depths.get(task.id) === depth).map((task) => {
          const result = results.find((entry) => entry.task_id === task.id);
          return <article className="task" key={task.id}>
            <div className="line"><code>{task.id}</code><Chip>{titleCase(task.agent)}</Chip>{result && <Status value={result.status} />}</div>
            <strong>{task.objective}</strong>
            {!!task.depends_on?.length && <div className="line muted"><GitBranch size={13} />Depends on {task.depends_on.join(", ")}</div>}
            {task.compute && task.compute !== "none" && <div className="muted">Compute · {titleCase(task.compute)}</div>}
            {result?.error && <Notice tone="negative">{result.error}</Notice>}
          </article>;
        })}</div>
      </div>)}
    </div>
    {!!plan.stop_conditions?.length && <div><h3>Stop conditions</h3>
      <ul className="caveat-list">{plan.stop_conditions.map((text) => <li key={text}>{text}</li>)}</ul></div>}
  </div>;
}

function ThreadList({ threads, selected, error }: { threads: ThreadSummary[]; selected?: string; error: unknown }) {
  const [filter, setFilter] = useState("");
  const results = threads.filter((thread) => thread.question.toLowerCase().includes(filter.trim().toLowerCase()));
  return <Panel className="threads-panel">
    <div className="panel-head"><div><MessageSquareText size={17} /><h2>Threads</h2></div>
      <a href={href("ask", "new")} className="button icon-button" aria-label="New thread"><Plus size={17} /></a>
    </div>
    <label className="thread-search"><Search size={15} /><input placeholder="Find a thread" aria-label="Find a thread"
      value={filter} onChange={(event) => setFilter(event.target.value)} /></label>
    <ErrorMessage error={error} />
    <ul className="thread-list">
      {results.map((thread) => <li key={thread.thread_id}>
        <a className="thread-link" href={href("ask", thread.thread_id)} aria-current={selected === thread.thread_id ? "location" : undefined}>
          <span className="thread-question">{thread.question}</span>
          <span className="thread-meta"><Status value={thread.status === "answered" && thread.verdict === "qualified" ? "qualified" : thread.status} />
            <ChevronRight size={14} aria-hidden="true" /></span>
        </a>
      </li>)}
    </ul>
    {!results.length && !error && <p className="timeline-empty">{filter ? "No matching threads." : "No questions yet."}</p>}
  </Panel>;
}

function Composer({ view, draftThread }: { view?: ThreadView; draftThread?: string }) {
  const [fresh, setFresh] = useState(!view);
  return <QuestionForm key={fresh ? "" : view?.summary.thread_id}
    view={view} draftThread={draftThread} fresh={fresh} toggle={() => setFresh(!fresh)} />;
}

function QuestionForm({ view, draftThread, fresh, toggle }: {
  view?: ThreadView; draftThread?: string; fresh: boolean; toggle: () => void;
}) {
  const { api, identity, canSend } = useApi();
  const client = useQueryClient();
  const thread = fresh ? undefined : view?.summary.thread_id;
  const { draft, edit, beginSubmit } = useDraft(thread ?? draftThread);
  const question = draft.text;
  const setQuestion = (text: string) => edit({ ...draft, text });
  const [external, setExternal] = useState(false);
  const questionId = useId();
  const questionInput = useRef<HTMLTextAreaElement>(null);
  const ask = useMutation({
    mutationFn: ({ request }: { request: AskRequest; draft: ReturnType<typeof beginSubmit> }) =>
      api.ask(request),
    onError: (_error, { draft }) => draft.refused(),
    onSuccess: () => {
      for (const key of ["threads", "thread", "answers"]) void client.invalidateQueries({ predicate: (query) => query.queryKey[3] === key });
    },
  });
  const blocked = identity.role === "viewer" || (!fresh && (view?.summary.status === "awaiting_human" || view?.summary.status === "running"));
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!canSend || blocked || ask.isPending || question.trim().length < 3) return;
    const origin = window.location.hash;
    const pending = beginSubmit();
    const request = { question: question.trim(), thread_id: thread ?? null, tags: external ? ["external"] : [] };
    ask.mutate({ request, draft: pending }, { onSuccess: (summary) => {
      if (pending.accepted() && window.location.hash === origin) go("ask", summary.thread_id);
    } });
  }
  return <form className="composer" onSubmit={submit}>
    <div className="section-heading"><label htmlFor={questionId}>{fresh ? "Ask a valuation question" : "Continue this thread"}</label>
      {view && <button type="button" className="text-button" onClick={toggle}>{fresh ? "Continue thread" : "Ask in new thread"}</button>}</div>
    {fresh && <div className="suggestions" aria-label="Suggested questions">
      {suggestions.map((suggestion) => <button type="button" key={suggestion} disabled={blocked}
        onClick={() => { setQuestion(suggestion); questionInput.current?.focus(); }}>
        <ArrowUpRight size={14} />{suggestion}
      </button>)}
    </div>}
    <textarea id={questionId} ref={questionInput} className="input" placeholder="Ask about a reserve movement, reporting basis or sensitivity…"
      value={question} onChange={(event) => setQuestion(event.target.value)} rows={2} maxLength={2000} readOnly={identity.role === "viewer"} />
    {blocked && <p className="muted">
      {identity.role === "viewer" ? "Switch to a requester or reviewer to submit questions." :
        "The current turn needs to finish before you can continue it."}</p>}
    <div className="section-heading">
      <label className="checkbox"><input type="checkbox" checked={external} onChange={(event) => setExternal(event.target.checked)} disabled={blocked} />External release review</label>
      <Button type="submit" tone="primary" disabled={!canSend || blocked || ask.isPending || question.trim().length < 3}>
        <Send size={15} />{ask.isPending ? "Submitting…" : "Ask"}
      </Button>
    </div>
    <ErrorMessage error={ask.error} />
  </form>;
}

function ThreadPanel({ view }: { view: ThreadView }) {
  const [tab, setTab] = useState<Tab>("answer");
  const aoc = readWaterfall(view.answer?.extra?.aoc_waterfall);
  return <Panel className="answer-panel">
    <div className="thread-header">
      <div className="line"><span className="overline">Current thread</span><Status value={view.summary.status} /></div>
      <h2>{view.summary.question}</h2>
      {view.answer?.extra?.selection ? <Selection {...answerPair(view.answer.extra.selection)}
        latest={view.answer.extra.selection.source === "latest"} /> : view.selection &&
        <Selection product={view.selection.selection.product}
          opening={view.selection.opening} closing={view.selection.closing} />}
      <div className="line muted">
        <Clock3 size={14} />{dateTime(view.summary.updated_at)}
        {typeof view.scope?.product === "string" && <><span aria-hidden="true">·</span><span>{view.scope.product}</span></>}
      </div>
    </div>
    <div className="tabs" aria-label="Thread views">
      {tabs.map(({ id, label, icon: Icon }) => <button type="button" key={id} aria-pressed={tab === id}
        onClick={() => setTab(id)}><Icon size={15} />{label}</button>)}
    </div>
    <div className="thread-body" aria-label={tabs.find((item) => item.id === tab)?.label}>
      {tab === "answer" && <div className="stack">
        {view.answer ? <>
          <div className="section-heading">
            <span className="overline">Audit verdict</span>
            {view.answer.verdict && <Status value={view.answer.verdict} />}
          </div>
          <AnswerText record={view.answer} evidence={view.evidence} />
          {aoc && <div className="answer-chart"><WaterfallView data={aoc} title="Analysis of change" /></div>}
          <a className="text-link" href={href("records", view.answer.answer_id)}>Open answer record <ArrowRight size={14} /></a>
        </> : view.pending?.length ? <Notice><ClipboardCheck size={17} />
          <div><strong>{view.pending[0].title}</strong><br /><a className="text-link" href={href("approvals", view.pending[0].interrupt_id)}>Review decision <ArrowRight size={14} /></a></div>
        </Notice> : view.summary.status === "running" ? <Waiting>Gathering evidence and checking the answer…</Waiting> :
          <Empty title={titleCase(view.summary.status)}>No released answer is available for this turn.</Empty>}
      </div>}
      {tab === "plan" && (view.plan ? <TaskGraph plan={view.plan} results={view.task_results} /> :
        <Empty title="Plan pending">The task graph appears after the scope is resolved.</Empty>)}
      {tab === "audit" && <AuditReportView report={view.audit ?? view.answer?.audit} draft={view.draft?.markdown ?? view.answer?.draft?.markdown} />}
    </div>
    <Composer view={view} />
  </Panel>;
}

export function Workspace({ id }: { id?: string }) {
  const threads = useApiQuery(["threads"], (api) => api.threads(), { refetchInterval: 10_000 });
  const selected = id === "new" ? undefined : id ?? threads.data?.[0]?.thread_id;
  const thread = useApiQuery(["thread", selected], (api) => api.thread(selected!), {
    enabled: Boolean(selected),
    refetchInterval: (query) => isActive(query.state.data?.summary.status) ? 5000 : false,
  });
  return <div className="page">
    <PageTitle title="Ask & threads">Ask a valuation question and follow the evidence through to the audited answer.</PageTitle>
    <div className="workspace-grid">
      <ThreadList threads={threads.data ?? []} selected={selected} error={threads.error} />
      {thread.data ? <ThreadPanel key={`answer-${selected}`} view={thread.data} /> : <Panel className="answer-panel">
        {thread.isFetching || (threads.isPending && id !== "new") ? <Waiting>Loading thread…</Waiting> : <>
          <ErrorMessage error={thread.error} /><Composer key={selected ?? id} draftThread={selected} />
        </>}
      </Panel>}
      {thread.data && <Timeline key={`activity-${selected}`} id={thread.data.summary.thread_id} active={isActive(thread.data.summary.status)} />}
    </div>
  </div>;
}
