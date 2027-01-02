import {
  Activity, ArrowRight, BookOpen, CheckCircle2, CircleDot, ClipboardCheck, FileCheck2, Fingerprint, GitBranch,
  Layers3, ListTree, Loader2, Plus, Search, Send, ShieldCheck, Workflow, Wrench,
} from "lucide-react";
import { useId, useRef, useState, type FormEvent } from "react";
import { useActivity } from "@/agents/activity";
import { AuditReportView } from "@/agents/Audit";
import { AnswerText } from "@/agents/Evidence";
import { AnswerCharts, exploring, LeftOut } from "@/agents/Explore";
import { isValuation } from "@/agents/lib/explorer";
import { dateTime, eventTime } from "@/agents/lib/format";
import { activityRows, decisionTitle, stepName } from "@/agents/lib/names";
import { answerPairs, questionsAbout, resolvePair, selectionPayload } from "@/agents/lib/selection";
import { isActive, threadStatus } from "@/agents/lib/status";
import { useAsk } from "@/agents/lib/useAsk";
import { useDraft } from "@/agents/lib/useDraft";
import { useHeld } from "@/agents/lib/useHeld";
import { item, QUESTION } from "@/agents/lists";
import { alone, Go, go } from "@/agents/places";
import { Agentic, useApi, useApiQuery, useValuations } from "@/agents/provider";
import { Records } from "@/agents/Records";
import { AnswerRuns, NoPair, Selection } from "@/agents/Selection";
import type { EventKind, Plan, TaskResult, ThreadSummary, ThreadView } from "@/agents/types";
import { area, Button, Chip, Empty, ErrorMessage, FieldBlock, input, link, Notice, PageHeader, Panel, Status, Waiting, Working } from "@/agents/ui";
import { Who } from "@/agents/Who";
import { idea, Segmented } from "@/components/ui";
import { cn } from "@/lib/format";
import { statusOf } from "@/lib/status";
import { useOpen } from "@/shell/router";

/** A question, its checked answer, how it was made, and every answer given before. */
export function AskScreen() {
  const past = useOpen("answer");
  const thread = useOpen("thread") ?? undefined;
  return <Agentic>
    <PageHeader title="Ask with evidence" subtitle="Each figure of an answer leads to the run it came from, and every answer is checked before you see it." actions={<><Segmented label="Questions or answers" value={past === null ? "ask" : "past"} onChange={(view) => go(view === "past" ? "records" : "ask")} options={[["ask", "Questions"], ["past", "Past answers"]]} /><Who /></>} />
    {past === null ? <AskPage id={thread} /> : <Records id={past || undefined} />}
  </Agentic>;
}

export function AskPage({ id }: { id?: string }) {
  const fresh = id === "new";
  const threads = useApiQuery(["threads"], (api) => api.threads(), { refetchInterval: 10_000 });
  const held = useHeld(fresh ? undefined : id || undefined, threads.data?.[0]?.thread_id);
  const selected = fresh ? undefined : held;
  const thread = useApiQuery(["thread", selected], (api) => api.thread(selected!), {
    enabled: !!selected,
    refetchInterval: (query) => (isActive(query.state.data?.summary.status) ? 5000 : false),
  });
  const view = thread.data;
  const waiting = !fresh && !thread.error && (selected ? thread.isPending : threads.isPending);
  return <div className={cn("grid items-start gap-4 @3xl/main:grid-cols-[15rem_minmax(0,1fr)]", view && "@6xl/main:grid-cols-[15rem_minmax(0,1fr)_18rem]")}>
    <ThreadList threads={threads.data ?? []} selected={selected} loading={threads.isPending} error={threads.error} />
    {view ? <ThreadPanel key={selected} view={view} error={thread.error} retry={() => void thread.refetch()} /> : <Panel>
      {waiting ? <Waiting>Loading the question</Waiting> : <>
        {thread.error && <div className="p-4"><ErrorMessage error={thread.error} retry={() => void thread.refetch()} /></div>}
        <QuestionForm key={selected ?? id} slot={selected} />
      </>}
    </Panel>}
    {view && <Timeline key={`activity-${selected}`} id={view.summary.thread_id} status={view.summary.status} />}
  </div>;
}

export function ThreadList({ threads, selected, loading, error }: { threads: ThreadSummary[]; selected?: string; loading: boolean; error: unknown }) {
  const [filter, setFilter] = useState("");
  const shown = threads.filter((thread) => thread.question.toLowerCase().includes(filter.trim().toLowerCase()));
  return <Panel className="overflow-hidden @3xl/main:row-span-2 @6xl/main:row-span-1">
    <div className="flex items-center gap-2 border-b border-border px-3 py-2.5">
      <h2 className="type-subhead flex-1">Questions</h2>
      <Button size="sm" icon={<Plus size={14} aria-hidden="true" />} onClick={() => go("ask", "new")}>New</Button>
    </div>
    {threads.length > 5 && <div className="p-2"><input className={input} placeholder="Find a question" aria-label="Find a question" value={filter} onChange={(event) => setFilter(event.target.value)} /></div>}
    <ErrorMessage error={error} />
    <ul className="scroll-thin max-h-52 overflow-auto p-2 @3xl/main:max-h-[68dvh]">
      {shown.map((thread) => <li key={thread.thread_id}>
        <Go page="ask" id={thread.thread_id} className={item(selected === thread.thread_id)} aria-current={selected === thread.thread_id || undefined}>
          <span className={QUESTION}>{thread.question}</span>
          <Status value={threadStatus(thread)} />
        </Go>
      </li>)}
    </ul>
    {loading && !error && <Waiting>Loading the questions</Waiting>}
    {!loading && !shown.length && !error && <p className="type-small px-4 pb-4 text-text-2">{filter ? "No question matches." : "No question yet."}</p>}
  </Panel>;
}

/** A new question, or the next one of the same conversation. */
export function QuestionForm({ view, slot }: { view?: ThreadView; slot?: string }) {
  const { identity, canSend, workspace } = useApi();
  const [fresh, setFresh] = useState(!view);
  const thread = fresh ? undefined : view?.summary.thread_id;
  const { draft, edit, beginSubmit, sending } = useDraft(thread ?? slot);
  const [external, setExternal] = useState(false);
  const ask = useAsk({ beginSubmit, sending });
  const field = useRef<HTMLTextAreaElement>(null);
  const id = useId();
  const viewer = identity.role === "viewer";
  const runs = useValuations(fresh || !!draft.choice);
  const valuations = (runs.data ?? []).filter(isValuation);
  const suggestions = fresh ? questionsAbout(runs.data ?? []) : [];
  // The two valuations the question is about: chosen in a chart or in Explore, else the last two of the
  // only product there is, until the reader removes them.
  const one = new Set(suggestions.map(({ choice: { product } }) => product)).size === 1;
  const choice = draft.choice === undefined && one ? suggestions[0].choice : draft.choice;
  const pair = choice && runs.data ? resolvePair(choice.product, valuations, choice) : undefined;
  const selection = pair && selectionPayload(pair, workspace);
  const ready = canSend && !viewer && !ask.pending && draft.text.trim().length >= 3 && (!choice || !!selection);
  function submit(event: FormEvent) {
    event.preventDefault();
    if (ready) ask.send({ question: draft.text.trim(), thread_id: thread ?? null, tags: external ? ["external"] : [], selection });
  }
  return <form className="flex flex-col gap-3 p-4" onSubmit={submit}>
    <div className="flex items-center justify-between gap-3">
      <label className="type-subhead" htmlFor={id}>{fresh ? "Ask a question about your valuations" : "Ask a follow-up"}</label>
      {view && <button type="button" className={link} onClick={() => setFresh(!fresh)}>{fresh ? "Follow up instead" : "Ask something new"}</button>}
    </div>
    {fresh && !viewer && !alone() && runs.data && !suggestions.length && <><LeftOut /><div className="inset"><NoPair product={valuations[0]?.products[0] ?? ""} valuations={valuations} /></div></>}
    {suggestions.length > 0 && <div className="flex flex-wrap gap-2" role="group" aria-label="Suggested questions">{suggestions.map(({ text, choice }) =>
      <button type="button" key={text} className={cn(idea, "text-left")} disabled={viewer} onClick={() => { edit({ text, choice }); field.current?.focus(); }}>{text}</button>)}</div>}
    <textarea id={id} ref={field} className={area} rows={3} maxLength={2000} readOnly={viewer} placeholder="For example: why did the reserve go up since last year?"
      value={draft.text} onChange={(event) => edit({ ...draft, text: event.target.value })} />
    {choice && <div className="inset stack-small" role="group" aria-label="What the question is about">
      {pair ? <Selection {...pair} missing={(run) => run !== pair.opening?.run_id && run !== pair.closing?.run_id} /> : runs.error ? <ErrorMessage error={runs.error} /> : <Waiting>Loading the two valuations</Waiting>}
      {runs.data && !selection && <p className="muted">One of the two valuations is no longer there. Remove them, or choose two others in Explore.</p>}
      <div className="flex gap-4"><Go className={link} page="explore" id={exploring(choice.product, choice.opening, choice.closing)}>Choose others</Go>
        <button type="button" className={link} onClick={() => edit({ text: draft.text, choice: null })}>Remove them</button></div>
    </div>}
    {fresh && !choice && !viewer && suggestions.length > 0 && <p className="muted">About two valuations of your own choice? <Go className={link} page="explore">Choose them in Explore</Go></p>}
    {viewer && <p className="muted">A viewer cannot ask. Change who you act as, at the top of the page.</p>}
    <div className="flex flex-wrap items-center justify-between gap-3">
      <label className="type-small flex items-center gap-2 text-text-2"><input type="checkbox" checked={external} disabled={viewer} onChange={(event) => setExternal(event.target.checked)} />A reviewer must release the answer</label>
      <Button type="submit" variant="primary" icon={<Send size={15} aria-hidden="true" />} busy={ask.pending} disabled={!ready && !ask.pending}>Ask</Button>
    </div>
    <ErrorMessage error={ask.error} />
  </form>;
}

/** What the current question is waiting for, when it has no answer of its own yet. */
function Turn({ view }: { view: ThreadView }) {
  const { status } = view.summary;
  const card = view.pending?.[0];
  if (status === "running") return <Working>Gathering evidence and checking the answer</Working>;
  if (status === "awaiting_human") return <Notice><ClipboardCheck size={17} aria-hidden="true" />
    <span>{card ? decisionTitle(card.title) : "This question waits for a decision."}</span>
    <Go className={link} page="approvals" id={card?.interrupt_id}>Decide <ArrowRight size={14} aria-hidden="true" /></Go></Notice>;
  return view.answer ? null : <Empty title={statusOf(status).label} icon={statusOf(status).icon}>No answer passed the checks. The activity says why. Ask again with the product and the dates you mean.</Empty>;
}

const TABS = [["answer", "Answer"], ["plan", "How it was made"], ["audit", "Checks"]] as const;

export function ThreadPanel({ view, error, retry }: { view: ThreadView; error: unknown; retry: () => void }) {
  const [tab, setTab] = useState<(typeof TABS)[number][0]>("answer");
  const { answer, summary } = view;
  const active = isActive(summary.status);
  const pair = answer?.extra?.selection && answerPairs(answer.extra.selection)[0];
  return <Panel>
    <header className="flex flex-col gap-2 border-b border-border p-4">
      <h2 className="font-[family-name:var(--font-display)] text-[22px] leading-7 font-semibold break-words">{summary.question}</h2>
      {answer?.extra?.selection ? <AnswerRuns selection={answer.extra.selection} /> : view.selection &&
        <Selection product={view.selection.selection.product} opening={view.selection.opening} closing={view.selection.closing} />}
      <div className="flex flex-wrap items-center gap-2"><Status value={threadStatus(summary)} /><span className="muted">{dateTime(summary.updated_at)}</span></div>
    </header>
    <div className="p-4">
      <Segmented label="What to show" className="mb-4" value={tab} onChange={setTab} options={TABS.map(([key, name]) => [key, name])} />
      {tab === "answer" && <div className="stack">
        <ErrorMessage error={error} retry={retry} />
        <Turn view={view} />
        {answer && <>
          {active && <div className="type-overline text-text-3">The answer before</div>}
          <AnswerText record={answer} evidence={view.evidence} />
          <AnswerCharts record={answer} evidence={view.evidence ?? []} />
          <div className="flex flex-wrap gap-x-5 gap-y-2">
            {pair?.opening && pair.closing && <Go className={link} page="explore" id={exploring(pair.product, pair.opening.run_id, pair.closing.run_id)}>Explore these two valuations <ArrowRight size={14} aria-hidden="true" /></Go>}
            <Go className={link} page="records" id={answer.answer_id}>Open the record of this answer <ArrowRight size={14} aria-hidden="true" /></Go>
          </div>
        </>}
      </div>}
      {tab === "plan" && (view.plan ? <TaskGraph plan={view.plan} results={view.task_results} /> :
        <Empty title={active ? "No plan yet" : "No plan"} icon={GitBranch}>{active ? "It appears once the question is understood." : "The question ended before a plan was written."}</Empty>)}
      {tab === "audit" && <AuditReportView pending={active} report={view.audit ?? answer?.audit} draft={view.draft?.markdown ?? answer?.draft?.markdown} />}
    </div>
    <div className="rounded-b-xl border-t border-border bg-surface-2/40">{active ? <div className="flex flex-wrap items-center justify-between gap-2 p-4">
      <span className="muted">You can ask a follow-up once this question is answered.</span><Go className={link} page="ask" id="new">Ask something new</Go>
    </div> : <QuestionForm key={summary.thread_id} view={view} />}</div>
  </Panel>;
}

/** The tasks behind an answer, each under those it waits for. */
function TaskGraph({ plan, results = [] }: { plan: Plan; results?: TaskResult[] }) {
  const tasks = new Map(plan.tasks.map((task) => [task.id, task]));
  const level = (id: string, branch: string[] = []): number => {
    const parents = (tasks.get(id)?.depends_on ?? []).filter((parent) => tasks.has(parent) && !branch.includes(parent));
    return parents.length ? 1 + Math.max(...parents.map((parent) => level(parent, [...branch, id]))) : 0;
  };
  const layers = [...new Set(plan.tasks.map((task) => level(task.id)))].sort((a, b) => a - b);
  return <div className="stack">
    <p className="text-text-2">{plan.interpretation}</p>
    <ol className="flex flex-col gap-3" aria-label="Tasks in order">{layers.map((depth) => <li key={depth} className="grid gap-3 @3xl/main:grid-cols-2">
      {plan.tasks.filter((task) => level(task.id) === depth).map((task) => {
        const result = results.find((entry) => entry.task_id === task.id);
        return <article key={task.id} className="flex flex-col gap-1.5 rounded-lg border border-border p-3">
          <div className="flex flex-wrap items-center gap-2"><Chip>{stepName(task.agent)}</Chip>{result && <Status value={result.status} />}</div>
          <div>{task.objective}</div>
          {!!task.depends_on?.length && <div className="muted">After {task.depends_on.map((id) => tasks.get(id)?.objective ?? id).join("; ")}</div>}
          {result?.error && <Notice tone="error"><span>{result.error}</span></Notice>}
        </article>;
      })}
    </li>)}</ol>
    {!!plan.stop_conditions?.length && <div><h3 className="type-subhead">It stops when</h3><ul className="caveat-list">{plan.stop_conditions.map((text) => <li key={text}>{text}</li>)}</ul></div>}
  </div>;
}

const ICONS: Record<EventKind, typeof Activity> = {
  status: CircleDot, node_started: Workflow, node_finished: CheckCircle2, scope: Search, plan: ListTree, tool_call: Wrench,
  tool_result: BookOpen, evidence: Fingerprint, finding: Layers3, job: Activity, interrupt: ClipboardCheck,
  audit: ShieldCheck, draft: FileCheck2, answer: CheckCircle2, error: Activity,
};

/** What the agents did for this question, as it happens. */
function Timeline({ id, status }: { id: string; status: ThreadSummary["status"] }) {
  const { events, stream } = useActivity(id, status);
  const rows = activityRows(events);
  const live = isActive(status);
  return <Panel className="@3xl/main:col-start-2 @6xl/main:col-start-auto">
    <div className="flex items-center gap-2 border-b border-border px-3 py-2.5"><h2 className="type-subhead flex-1">Activity</h2><Status value={status === "awaiting_human" && stream.status === "recorded" ? status : stream.status} /></div>
    <ErrorMessage error={stream.status === "stopped" ? stream.error : undefined} />
    {rows.length > 0 && <ol className="scroll-thin flex max-h-[70dvh] flex-col gap-3 overflow-auto p-3" aria-label="Activity of this question" aria-live={live ? "polite" : "off"}>
      {rows.map((row) => {
        const Icon = row.open && live ? Loader2 : ICONS[row.kind];
        const more = row.events.flatMap(({ payload }) => (payload && Object.keys(payload).some((key) => key !== "detail") ? [payload] : []));
        return <li key={row.key} className="flex gap-2.5">
          <span className="grid size-6 shrink-0 place-items-center rounded-md bg-accent-soft text-accent-text"><Icon size={14} className={Icon === Loader2 ? "animate-spin" : undefined} aria-hidden="true" /></span>
          <div className="min-w-0 flex-1">
            <div className="flex items-baseline justify-between gap-2"><span className="text-[13px] leading-[18px] font-medium break-words" title={row.id}>{row.title}</span>
              <time className="type-caption shrink-0 font-normal text-text-3" dateTime={row.at}>{eventTime(row.at)}</time></div>
            {row.note && <p className="type-caption font-normal break-words text-text-2">{row.note}</p>}
            {more.length > 0 && <details className="type-caption"><summary>Details</summary>{more.map((payload, i) => <FieldBlock key={i} value={payload} />)}</details>}
          </div>
        </li>;
      })}
    </ol>}
    {!rows.length && stream.status !== "stopped" && <p className="type-small p-3 text-text-2">{stream.status === "recorded" ? "No activity was recorded." : stream.status === "paused" ? "It goes on when the studio answers again." : "Waiting for the first step."}</p>}
  </Panel>;
}
