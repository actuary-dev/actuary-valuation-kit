import {
  Activity, ArrowDown, ArrowRight, ArrowUpRight, BookOpen, CheckCircle2, ChevronRight, CircleDot,
  ClipboardCheck, Clock3, FileCheck2, Fingerprint, GitBranch, Layers3, ListTree, LoaderCircle, MessageSquareText,
  Plus, Search, Send, ShieldCheck, Workflow, Wrench,
} from "lucide-react";
import { useId, useRef, useState, type FormEvent } from "react";
import { useActivity } from "@/api/activity";
import { useApi, useApiQuery } from "@/api/provider";
import type { EventKind, Plan, TaskResult, ThreadSummary, ThreadView } from "@/api/types";
import { AuditReportView } from "@/components/Audit";
import { AnswerRuns, Selection } from "@/components/Selection";
import { useAsk } from "@/lib/useAsk";
import { useDraft } from "@/lib/useDraft";
import { useHeld } from "@/lib/useHeld";
import { AnswerText } from "@/components/Evidence";
import { WaterfallView, readWaterfall } from "@/components/Waterfall";
import {
  Button, Chip, Empty, ErrorMessage, FieldBlock, Notice, PageTitle, Panel, Status, Waiting, Working,
} from "@/components/ui";
import { dateTime, eventTime, productName, titleCase } from "@/lib/format";
import { activityRows, decisionTitle, stepName } from "@/lib/names";
import { isActive, statusMeta, threadStatus } from "@/lib/status";
import { suggestions } from "@/api/walkthroughs";
import { href } from "@/route";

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

function Timeline({ id, status }: { id: string; status: ThreadSummary["status"] }) {
  const { events, stream } = useActivity(id, status);
  const rows = activityRows(events);
  const live = isActive(status);
  return <Panel className="timeline-panel">
    <div className="panel-head">
      <div><Activity size={17} aria-hidden="true" /><h2>Activity</h2></div>
      <Status value={stream.status} />
    </div>
    <ErrorMessage error={stream.status === "stopped" ? stream.error : undefined} />
    {rows.length > 0 && <ol className="timeline" aria-label="Thread activity" aria-live={live ? "polite" : "off"}>
      {rows.map((row) => {
        const Icon = icons[row.kind];
        const payloads = row.events.flatMap(({ payload }) => payload &&
          Object.keys(payload).some((key) => key !== "detail") ? [payload] : []);
        return <li key={row.key}>
          <div className={`event-icon ${row.kind === "answer" ? "teal" : ""}`}>
            {row.open && live ? <LoaderCircle size={14} className="busy" aria-hidden="true" /> : <Icon size={14} aria-hidden="true" />}</div>
          <div className="event-copy">
            <div className="event-title"><strong title={row.kind.startsWith("tool") ? row.id : undefined}>{row.title}</strong><time dateTime={row.at}>{eventTime(row.at)}</time></div>
            {row.note && <p>{row.note}</p>}
            {row.id && !row.kind.startsWith("tool") && <code>{row.id}</code>}
            {payloads.length > 0 && <details><summary>Event details</summary>
              {payloads.map((payload, index) => <FieldBlock key={index} value={payload} />)}</details>}
          </div>
        </li>;
      })}
    </ol>}
    {!rows.length && stream.status !== "stopped" && <p className="timeline-empty">
      {stream.status === "recorded" ? "No activity was recorded." : stream.status === "paused" ?
        "Activity continues when the service reconnects." : "Waiting for activity…"}</p>}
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
            <div className="line"><code>{task.id}</code><Chip>{stepName(task.agent)}</Chip>{result && <Status value={result.status} />}</div>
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

function ThreadList({ threads, selected, loading, error }: {
  threads: ThreadSummary[]; selected?: string; loading: boolean; error: unknown;
}) {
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
          <span className="thread-meta"><Status value={threadStatus(thread)} />
            <ChevronRight size={14} aria-hidden="true" /></span>
        </a>
      </li>)}
    </ul>
    {loading && !error && <Waiting>Loading threads…</Waiting>}
    {!loading && !results.length && !error && <p className="timeline-empty">{filter ? "No matching threads." : "No questions yet."}</p>}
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
  const { identity, canSend } = useApi();
  const thread = fresh ? undefined : view?.summary.thread_id;
  const { draft, edit, beginSubmit, sending } = useDraft(thread ?? draftThread);
  const question = draft.text;
  const setQuestion = (text: string) => edit({ ...draft, text });
  const [external, setExternal] = useState(false);
  const questionId = useId();
  const questionInput = useRef<HTMLTextAreaElement>(null);
  const ask = useAsk("ask", { beginSubmit, sending });
  const blocked = identity.role === "viewer" || (!fresh && (view?.summary.status === "awaiting_human" || view?.summary.status === "running"));
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!canSend || blocked || ask.pending || question.trim().length < 3) return;
    ask.send({ question: question.trim(), thread_id: thread ?? null, tags: external ? ["external"] : [] });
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
      <Button type="submit" tone="primary" disabled={!canSend || blocked || ask.pending || question.trim().length < 3}>
        <Send size={15} />{ask.pending ? "Submitting…" : "Ask"}
      </Button>
    </div>
    <ErrorMessage error={ask.error} />
  </form>;
}

/** What the current turn is waiting for, when it has no answer of its own yet. */
function Turn({ view }: { view: ThreadView }) {
  const { status } = view.summary;
  const card = view.pending?.[0];
  if (status === "running") return <Working>Gathering evidence and checking the answer…</Working>;
  if (status === "awaiting_human") return <Notice><ClipboardCheck size={17} aria-hidden="true" />
    <div><strong>{card ? decisionTitle(card.title) : "A decision is needed before this turn can continue."}</strong><br />
      <a className="text-link" href={href("approvals", card?.interrupt_id)}>Review decision <ArrowRight size={14} aria-hidden="true" /></a></div>
  </Notice>;
  return view.answer ? null : <Empty title={statusMeta(status).label} icon={statusMeta(status).icon}>
    No released answer is available for this turn.</Empty>;
}

function ThreadPanel({ view, error, retry }: { view: ThreadView; error: unknown; retry: () => void }) {
  const [tab, setTab] = useState<Tab>("answer");
  const active = isActive(view.summary.status);
  const aoc = readWaterfall(view.answer?.extra?.aoc_waterfall);
  return <Panel className="answer-panel">
    <div className="thread-header">
      <div className="line"><span className="overline">Current thread</span><Status value={threadStatus(view.summary)} /></div>
      <h2>{view.summary.question}</h2>
      {view.answer?.extra?.selection ? <AnswerRuns selection={view.answer.extra.selection} /> :
        view.selection &&
        <Selection product={view.selection.selection.product}
          opening={view.selection.opening} closing={view.selection.closing} />}
      <div className="line muted">
        <Clock3 size={14} aria-hidden="true" />Updated {dateTime(view.summary.updated_at)}
        {typeof view.scope?.product === "string" && <><span aria-hidden="true">·</span><span>{productName(view.scope.product)}</span></>}
      </div>
    </div>
    <div className="tabs" aria-label="Thread views">
      {tabs.map(({ id, label, icon: Icon }) => <button type="button" key={id} aria-pressed={tab === id}
        onClick={() => setTab(id)}><Icon size={15} />{label}</button>)}
    </div>
    <div className="thread-body" aria-label={tabs.find((item) => item.id === tab)?.label}>
      {tab === "answer" && <div className="stack">
        <ErrorMessage error={error} retry={retry} />
        <Turn view={view} />
        {view.answer && <>
          <div className="section-heading">
            <span className="overline">{active ? "Earlier answer" : "Audit verdict"}</span>
            {view.answer.verdict && <Status value={view.answer.verdict} />}
          </div>
          <AnswerText record={view.answer} evidence={view.evidence} />
          {aoc && <div className="answer-chart"><WaterfallView data={aoc} title="Analysis of change" /></div>}
          <a className="text-link" href={href("records", view.answer.answer_id)}>Open answer record <ArrowRight size={14} aria-hidden="true" /></a>
        </>}
      </div>}
      {tab === "plan" && (view.plan ? <TaskGraph plan={view.plan} results={view.task_results} /> :
        active ? <Empty title="Plan pending" icon={GitBranch}>The task plan appears after the scope is resolved.</Empty> :
          <Empty title="No task plan" icon={GitBranch}>This turn ended before a plan was written.</Empty>)}
      {tab === "audit" && <AuditReportView pending={active} report={view.audit ?? view.answer?.audit} draft={view.draft?.markdown ?? view.answer?.draft?.markdown} />}
    </div>
    <Composer view={view} />
  </Panel>;
}

export function Workspace({ id }: { id?: string }) {
  const threads = useApiQuery(["threads"], (api) => api.threads(), { refetchInterval: 10_000 });
  const held = useHeld(id === "new" ? undefined : id, threads.data?.[0]?.thread_id);
  const selected = id === "new" ? undefined : held;
  const thread = useApiQuery(["thread", selected], (api) => api.thread(selected!), {
    enabled: Boolean(selected),
    refetchInterval: (query) => isActive(query.state.data?.summary.status) ? 5000 : false,
  });
  return <div className="page">
    <PageTitle title="Ask & threads">Ask a valuation question and follow the evidence through to the audited answer.</PageTitle>
    <div className="workspace-grid">
      <ThreadList threads={threads.data ?? []} selected={selected} loading={threads.isPending} error={threads.error} />
      {thread.data ? <ThreadPanel key={`answer-${selected}`} view={thread.data} error={thread.error} retry={() => void thread.refetch()} /> :
        <Panel className="answer-panel">
          {id !== "new" && !thread.error && (selected ? thread.isPending : threads.isPending) ? <Waiting>Loading thread…</Waiting> : <>
            {thread.error && <div className="padded"><ErrorMessage error={thread.error} retry={() => void thread.refetch()} /></div>}
            <Composer key={selected ?? id} draftThread={selected} />
          </>}
        </Panel>}
      {thread.data && <Timeline key={`activity-${selected}`} id={thread.data.summary.thread_id} status={thread.data.summary.status} />}
    </div>
  </div>;
}
