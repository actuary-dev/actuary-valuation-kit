/** Reviewer workbench (WP14; plan §§8.5, 11 M1 and 14): queue, answer, rubric and history. */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, History, Keyboard, ShieldAlert, UserCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Agentic, useApi, useApiQuery } from "@/agents/provider";
import type { AnswerRecord, EvidenceItem, OnlineQueueItem, ReviewQueueItem, ReviewRecord } from "@/agents/types";
import { AuditReportView } from "@/agents/Audit";
import { AnswerText, EvidenceDrawer } from "@/agents/Evidence";
import { RunRefs } from "@/agents/Selection";
import { area, Button, Chip, Empty, ErrorMessage, Field, link, Notice, PageHeader, Panel, Select, Status, Table, Waiting } from "@/agents/ui";
import { GROUP, item as entry, LIST, QUESTION } from "@/agents/lists";
import { ROLES, Who } from "@/agents/Who";
import { dateTime } from "@/agents/lib/format";
import { figureName, methodName } from "@/agents/lib/names";
import {
  applyAction, criteria, draftProblems, emptyDraft, failureLabel, failures, flagLabels, fromEditable,
  historyRows, nextWaiting, queueGroups, reviewBlock, reviewRequest, shortcut, verdictLabel, verdicts,
  type Criterion, type ReviewAction, type ReviewDraft,
} from "@/agents/lib/review";
import { statusOf } from "@/lib/status";
import { useOpen } from "@/shell/router";
import { useHeld } from "@/agents/lib/useHeld";
import { AskFirst, Go, go } from "@/agents/places";
import { OnlineAnnotation, OnlineQuality } from "@/agents/OnlineQuality";

function QueuePanel({ items, selected, online }: {
  items: ReturnType<typeof queueGroups>; selected?: string; online?: OnlineQueueItem[];
}) {
  return <Panel className="overflow-hidden @3xl/main:row-span-2 @6xl/main:row-span-1">
    <h2 className="type-subhead border-b border-border px-3 py-2.5">Answers</h2>
    {online && <OnlineAnnotation items={online} selected={selected} />}
    {items.map((group) => <section key={group.key} aria-label={group.label} className="border-b border-border last:border-0">
      <h3 className={GROUP}>{group.label}<span aria-hidden="true">{group.items.length}</span>
        <span className="sr-only">, {group.items.length} {group.items.length === 1 ? "answer" : "answers"}</span></h3>
      {group.items.length ? <ul className={LIST}>
        {group.items.map((item) => <li key={item.answer_id}>
          <Go className={entry(selected === item.answer_id)} page="review" id={item.answer_id} aria-current={selected === item.answer_id || undefined}>
            <span className={QUESTION}>{item.question}</span>
            <span className="line">
              {item.current ? <Status value={item.current.verdict} /> : item.verdict && <Status value={item.verdict} />}
              {item.flags.map((flag) => <Chip key={flag} tone="warn">{flagLabels[flag]}</Chip>)}
            </span>
          </Go>
        </li>)}
      </ul> : <p className="muted px-4 pb-3">{group.empty}</p>}
    </section>)}
  </Panel>;
}

function AnswerPanel({ item, answer, evidence, error, retry }: {
  item: ReviewQueueItem; answer?: AnswerRecord; evidence?: EvidenceItem[]; error: unknown; retry: () => void;
}) {
  const [selected, setSelected] = useState<{ thread: string; id: string } | null>(null);
  return <Panel className="stack p-4">
    <div className="section-heading wrap">
      <div><div className="type-overline text-text-3">{item.status === "answered" ? "Released answer" : statusOf(item.status).label}</div>
        <h2 className="type-title">{item.question}</h2></div>
      <div className="line">{item.verdict && <Status value={item.verdict} />}
        {item.flags.map((flag) => <Chip key={flag} tone="warn">{flagLabels[flag]}</Chip>)}</div>
    </div>
    <div className="line muted">
      <span>Asked by <strong>{item.requester_id}</strong></span><span>·</span><span>{dateTime(item.created_at)}</span>
      <span>·</span><Go className={link} page="ask" id={item.thread_id}>Open the question</Go>
    </div>
    {answer ? <AnswerText key={answer.answer_id} record={answer} evidence={evidence} /> : !error && <Waiting>Loading the answer</Waiting>}
    <ErrorMessage error={error} retry={retry} />
    {answer && <section className="stack-small">
      <h3 className="type-subhead">Figures in this answer</h3>
      {answer.appendix.length ? <Table label="Figures in this answer">
        <thead><tr><th scope="col">Figure</th><th scope="col" className="num">Value</th><th scope="col">Runs</th></tr></thead>
        <tbody>{answer.appendix.map((row) => <tr key={row.evidence_id}>
          <td className="whitespace-normal"><button type="button" className={`${link} text-left`} onClick={() => setSelected({ thread: answer.thread_id, id: row.evidence_id })}>{figureName(row.label)}</button>
            <details className="recipe"><summary>{methodName(row.query_or_function)}</summary><code>{row.query_or_function}</code></details></td>
          <td className="num">{row.formatted}</td><td className="whitespace-normal"><RunRefs ids={row.run_ids} /></td>
        </tr>)}</tbody>
      </Table> : <p className="muted">This answer cites no figures.</p>}
    </section>}
    {answer && <section className="stack-small" aria-label="Checks">
      <h3 className="type-subhead">Checks</h3>
      <AuditReportView report={answer.audit} draft={answer.draft?.markdown} />
    </section>}
    <code className="muted">{item.answer_id} · sha256 {item.answer_sha256.slice(0, 16)}</code>
    <EvidenceDrawer selected={selected} onClose={() => setSelected(null)} />
  </Panel>;
}

function RubricPanel({ item, onRecorded }: { item: ReviewQueueItem; onRecorded: (record: ReviewRecord) => void }) {
  const { api, identity, canSend } = useApi();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<ReviewDraft>(emptyDraft);
  const [active, setActive] = useState<Criterion>("clarity");
  const comment = useRef<HTMLTextAreaElement>(null);
  const blocked = reviewBlock(identity, item);
  const problems = draftProblems(draft);
  const [recording, setRecording] = useState(false);
  const save = useMutation({
    mutationFn: () => api.review(reviewRequest(item, draft)),
    onMutate: () => setRecording(true),
    onSettled: () => setRecording(false),
    onSuccess: (record) => {
      void queryClient.invalidateQueries({
        predicate: (query) => ["review-queue", "reviews", "online-queue"].includes(String(query.queryKey[1])),
      });
      setDraft(emptyDraft);
      setActive("clarity");
      onRecorded(record);
    },
  });
  const locked = Boolean(blocked) || recording;
  const ready = canSend && !locked && !problems.length;

  function act(action: ReviewAction) {
    if (locked) return;
    if (action.kind === "submit") {
      if (ready) save.mutate();
      return;
    }
    if (action.kind === "move") setActive(action.criterion);
    if (action.kind === "score") setActive(action.next);
    setDraft((current) => applyAction(current, action));
    if (action.kind === "verdict" && action.verdict === "sign_off_with_comments") {
      requestAnimationFrame(() => comment.current?.focus());
    }
  }
  const latest = useRef(act);
  latest.current = act;
  const activeRef = useRef(active);
  activeRef.current = active;
  useEffect(() => {
    if (blocked) return;
    function onKey(event: KeyboardEvent) {
      if (event.defaultPrevented || fromEditable(event.target)) return;
      const action = shortcut(event, activeRef.current);
      if (!action) return;
      event.preventDefault();
      latest.current(action);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [blocked]);

  return <Panel className="stack p-4">
    <div className="section-heading"><div className="line"><UserCheck size={17} /><h2 className="type-subhead">Your review</h2></div>
      <Chip>{identity.user} · {ROLES[identity.role][0]}</Chip></div>
    {blocked && <Notice><ShieldAlert size={16} aria-hidden="true" /><span>{blocked}</span></Notice>}
    <fieldset className="review-fieldset" disabled={locked}>
      {criteria.map(({ key, label, help }) => <div key={key} className="rubric-row" data-active={active === key || undefined}>
        <div className="stack-small"><strong id={`rubric-${key}`}>{label}</strong><span className="muted">{help}</span></div>
        <div role="radiogroup" aria-labelledby={`rubric-${key}`} className="score-group">
          {[1, 2, 3, 4, 5].map((value) => <button key={value} type="button" role="radio"
            aria-checked={draft.scores[key] === value} className="score-button"
            onClick={() => act({ kind: "score", criterion: key, value, next: key })}>{value}</button>)}
        </div>
      </div>)}
      <div role="radiogroup" aria-label="Verdict" className="verdict-group">
        {verdicts.map(({ key, label, shortcut: letter }) => <button key={key} type="button" role="radio"
          aria-checked={draft.verdict === key} className={`verdict-button ${key}`}
          onClick={() => act({ kind: "verdict", verdict: key })}>
          {label}<kbd aria-hidden="true">{letter}</kbd></button>)}
      </div>
      {draft.verdict === "reject" && <Field label="What is wrong">
        <Select value={draft.failure ?? ""} onChange={(event) => setDraft({ ...draft,
          failure: (event.target.value || null) as ReviewDraft["failure"] })}>
          <option value="">Choose what is wrong</option>
          {failures.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
        </Select>
      </Field>}
      <Field label={draft.verdict === "sign_off_with_comments" ? "Comments (required)" : "Comments"}>
        <textarea ref={comment} className={area} rows={4} maxLength={4000} value={draft.comment}
          onChange={(event) => setDraft({ ...draft, comment: event.target.value })}
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
              event.preventDefault();
              act({ kind: "submit" });
            }
          }} />
      </Field>
    </fieldset>
    {!blocked && problems.length > 0 && <ul className="review-problems" aria-live="polite">
      {problems.map((problem) => <li key={problem}>{problem}</li>)}</ul>}
    <ErrorMessage error={save.error} />
    <Button variant="primary" icon={<CheckCircle2 size={16} aria-hidden="true" />} busy={recording} disabled={!ready && !recording} onClick={() => act({ kind: "submit" })}>Record my review</Button>
    <p className="muted review-keys"><Keyboard size={14} aria-hidden="true" />
      <span><kbd>1</kbd>–<kbd>5</kbd> score · <kbd>↑</kbd><kbd>↓</kbd> criterion · <kbd>S</kbd> <kbd>C</kbd> <kbd>R</kbd> verdict · <kbd>Ctrl</kbd>+<kbd>Enter</kbd> record</span></p>
  </Panel>;
}

function HistoryPanel({ item, records, error }: { item: ReviewQueueItem; records?: ReviewRecord[]; error: unknown }) {
  const rows = historyRows(records ?? [], item);
  return <Panel className="stack p-4">
    <div className="line"><History size={17} /><h2 className="type-subhead">Reviews so far</h2></div>
    <ErrorMessage error={error} />
    {records === undefined ? !error && <Waiting>Loading the reviews</Waiting> : rows.length ? <ol className="review-history" aria-label="Review history">
      {rows.map(({ record, state }) => <li key={record.review_id} className="inset stack-small">
        <div className="line"><Status value={record.verdict} /><Status value={state} />
          {record.failure && <Chip tone="bad">{failureLabel(record.failure)}</Chip>}</div>
        <span className="muted">Reviewed by <strong>{record.reviewer_id}</strong> · {dateTime(record.created_at)}</span>
        <span className="muted mono">clarity {record.scores.clarity} · caveats {record.scores.caveats} · no over-claiming {record.scores.no_over_claiming} · overall {record.scores.overall}</span>
        {record.comment && <p className="review-comment">{record.comment}</p>}
        <code className="muted">{record.review_id}</code>
      </li>)}
    </ol> : <p className="muted">No review of this answer yet.</p>}
  </Panel>;
}

/** Answers that somebody else asked for, to read, score and sign off. */
export function ReviewScreen() {
  const id = useOpen("answer") || undefined;
  return <Agentic>
    <PageHeader title="Review answers" subtitle="Sign off the answers that others asked for. Nobody reviews an answer to their own question." actions={<Who />} />
    <Review id={id} />
  </Agentic>;
}

export function Review({ id }: { id?: string }) {
  const { identity } = useApi();
  const canReadOnline = identity.role === "reviewer" || identity.role === "admin";
  const [window, setWindow] = useState(100);
  const scores = useApiQuery(["online-scores", window], (api) => api.onlineScores(window),
    { enabled: canReadOnline, refetchInterval: 10_000 });
  const annotations = useApiQuery(["online-queue"], (api) => api.onlineQueue(),
    { enabled: canReadOnline, refetchInterval: 10_000 });
  const queue = useApiQuery(["review-queue"], (api) => api.reviewQueue());
  const online = annotations.data?.items;
  const flagged = new Set(online?.map((entry) => entry.answer_id));
  const groups = queueGroups(queue.data)
    .map((group) => ({ ...group, items: group.items.filter((entry) => !flagged.has(entry.answer_id)) }));
  // Wait for both queues: the flagged answers come first and must not displace an open one.
  const selectedId = useHeld(id, online?.[0]?.answer_id ?? queue.data?.items[0]?.answer_id,
    !canReadOnline || !annotations.isPending);
  const item = online?.find((entry) => entry.answer_id === selectedId)
    ?? queue.data?.items.find((entry) => entry.answer_id === selectedId);
  const answer = useApiQuery(["answer", selectedId], (api) => api.answer(selectedId!), { enabled: Boolean(item) });
  const thread = useApiQuery(["thread", answer.data?.thread_id], (api) => api.thread(answer.data!.thread_id),
    { enabled: Boolean(answer.data?.thread_id) });
  const history = useApiQuery(["reviews", selectedId], (api) => api.reviews(selectedId), { enabled: Boolean(item) });
  const [recorded, setRecorded] = useState<ReviewRecord | null>(null);
  const shown = recorded?.answer_id === selectedId ? recorded : null;
  const next = recorded
    ? online?.find((entry) => entry.answer_id !== recorded.answer_id)?.answer_id
      ?? nextWaiting(queue.data, recorded.answer_id)
    : undefined;
  const data = queue.data;
  return <>
    {data && <div className="type-small flex flex-wrap items-baseline gap-x-5 gap-y-1 text-text-2" aria-label="Review progress">
      <span><strong>{data.signed_off}</strong> signed off</span>
      <span><strong>{data.reviewed}</strong> of <strong>{data.released}</strong> released answers reviewed</span>
      <span className="muted">The target for a release is 30 signed off.</span>
    </div>}
    {shown && <Notice tone="ok"><CheckCircle2 size={16} aria-hidden="true" />
      <span role="status">Review recorded: {verdictLabel(shown.verdict)} ({shown.review_id}).</span>
      {next && <Button variant="ghost" onClick={() => { setRecorded(null); go("review", next); }}>Next waiting answer</Button>}
    </Notice>}
    <ErrorMessage error={queue.error ?? annotations.error} />
    {queue.isPending && !queue.error && <Waiting>Loading the answers</Waiting>}
    {data && !data.items.length && !online?.length && !canReadOnline &&
      <Panel><Empty title="No answer to review yet" action={<AskFirst />}>An answer the agents release shows here.</Empty></Panel>}
    {(online !== undefined || Boolean(data?.items.length)) && <div className="grid items-start gap-4 @3xl/main:grid-cols-[15rem_minmax(0,1fr)] @6xl/main:grid-cols-[16rem_minmax(0,1fr)_21rem]">
      <QueuePanel items={groups} selected={selectedId} online={online} />
      {item ? <AnswerPanel item={item} answer={answer.data} evidence={thread.data?.evidence}
        error={answer.error} retry={() => void answer.refetch()} />
        : selectedId && <Panel><Empty title="This answer is not in the list">Choose one from the list.</Empty></Panel>}
      {item && <div className="stack @3xl/main:col-start-2 @6xl/main:col-start-auto">
        <RubricPanel key={`${item.answer_id}:${item.answer_sha256}`} item={item} onRecorded={(record) => {
          setRecorded(record);
          // Keep the reviewed answer open: without an id the first queue item would change.
          if (record.answer_id !== id) go("review", record.answer_id);
        }} />
        <HistoryPanel item={item} records={history.data} error={history.error} />
      </div>}
    </div>}
    {canReadOnline && <OnlineQuality scores={scores.data} waiting={annotations.data?.waiting}
      window={window} setWindow={setWindow} error={scores.error} />}
  </>;
}
