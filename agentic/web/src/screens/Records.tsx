import { FileCheck2, Fingerprint, Search, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { useApiQuery } from "@/api/provider";
import { AuditReportView } from "@/components/Audit";
import { AnswerText, EvidenceDrawer } from "@/components/Evidence";
import { JsonExport } from "@/components/JsonExport";
import { RunRefs } from "@/components/Selection";
import {
  Button, Empty, ErrorMessage, Field, PageTitle, Panel, Select, Status, Table, Waiting, preserveFocus,
} from "@/components/ui";
import { dateTime } from "@/lib/format";
import { figureName } from "@/lib/names";
import { isActive } from "@/lib/status";
import { useHeld } from "@/lib/useHeld";
import { go, href } from "@/route";

export function Records({ id }: { id?: string }) {
  const answers = useApiQuery(["answers"], (api) => api.answers());
  const answer = useApiQuery(["answer", id], (api) => api.answer(id!), { enabled: Boolean(id) });
  const thread = useApiQuery(["thread", answer.data?.thread_id], (api) => api.thread(answer.data!.thread_id),
    { enabled: Boolean(answer.data?.thread_id) });
  const [search, setSearch] = useState("");
  const [tab, setTab] = useState<"answers" | "evidence">("answers");
  const [selected, setSelected] = useState<{ thread: string; id: string } | null>(null);
  const needle = search.trim().toLowerCase();
  const filteredAnswers = answers.data?.filter((item) =>
    [item.answer_id, item.thread_id, item.question, item.verdict, item.status].join(" ").toLowerCase().includes(needle)) ?? [];
  const evidenceRows = (answers.data ?? []).flatMap((record) => record.appendix.map((row) => ({ record, row })))
    .filter(({ row }) => [row.evidence_id, row.label, row.formatted, ...row.run_ids].join(" ").toLowerCase().includes(needle));
  const selectedAnswer = answer.data;
  return <div className="page">
    <PageTitle title="Evidence records">Search released answers and the figures in their evidence appendices.</PageTitle>
    <Panel className="padded stack">
      <div className="section-heading wrap">
        <div className="tabs inline-tabs" aria-label="Record types">
          <button type="button" aria-pressed={tab === "answers"} onClick={() => setTab("answers")}><FileCheck2 size={16} />Answers</button>
          <button type="button" aria-pressed={tab === "evidence"} onClick={() => setTab("evidence")}><Fingerprint size={16} />Evidence</button>
        </div>
        <div className="line">
          <label className="search-box"><Search size={16} />
            <input aria-label="Search records" placeholder="Search records" value={search} onChange={(event) => setSearch(event.target.value)} />
          </label>
          <JsonExport key={tab} disabled={answers.isPending} filename={`avk-${tab}.json`} label="JSON"
            value={() => tab === "answers" ? filteredAnswers : evidenceRows.map(({ row, record }) => ({ ...row, thread_id: record.thread_id, answer_id: record.answer_id }))} />
        </div>
      </div>
      <ErrorMessage error={answers.error} />
      {answers.isPending && !answers.error && <Waiting>Loading records…</Waiting>}
      {tab === "answers" && (filteredAnswers.length ? <Table label="Answer records">
        <thead><tr><th scope="col">Question</th><th scope="col">Status</th><th scope="col">Audit verdict</th><th scope="col">Recorded</th></tr></thead>
        <tbody>{filteredAnswers.map((record) => <tr key={record.answer_id}>
          <td className="wrap-cell"><a className="text-link" href={href("records", record.answer_id)}>{record.question}</a></td>
          <td><Status value={record.status} /></td><td>{record.verdict ? <Status value={record.verdict} /> : "–"}</td>
          <td>{dateTime(record.created_at)}</td>
        </tr>)}</tbody>
      </Table> : answers.isSuccess && <Empty title={needle ? "No matching answers" : "No answers recorded"} icon={FileCheck2} />)}
      {tab === "evidence" && (evidenceRows.length ? <Table label="Evidence records">
        <thead><tr><th scope="col">Figure</th><th scope="col" className="num">Value</th><th scope="col">Evidence ID</th><th scope="col">Runs</th></tr></thead>
        <tbody>{evidenceRows.map(({ row, record }, i) => <tr key={`${record.answer_id}-${row.evidence_id}-${i}`}>
          <td className="wrap-cell"><Button tone="ghost" className="cell-link" onClick={(event) => {
            preserveFocus(event.currentTarget); setSelected({ thread: record.thread_id, id: row.evidence_id });
          }}>{figureName(row.label)}</Button></td><td className="num mono">{row.formatted}</td>
          <td><code>{row.evidence_id}</code></td><td className="wrap-cell"><RunRefs ids={row.run_ids} /></td>
        </tr>)}</tbody>
      </Table> : answers.isSuccess && <Empty title={needle ? "No matching evidence" : "No evidence recorded"} icon={Fingerprint} />)}
    </Panel>
    <ErrorMessage error={answer.error} />
    {id && answer.isPending && !answer.error && <Waiting>Loading answer record…</Waiting>}
    {selectedAnswer && <Panel className="padded stack">
      <div className="section-heading wrap"><div><div className="overline">Answer record</div><h2>{selectedAnswer.question}</h2></div>
        <div className="line">{selectedAnswer.verdict && <Status value={selectedAnswer.verdict} />}
          <JsonExport key={selectedAnswer.answer_id} filename={`${selectedAnswer.answer_id}.json`} label="answer" value={() => selectedAnswer} /></div>
      </div>
      <a className="text-link" href={href("ask", selectedAnswer.thread_id)}>Open thread</a>
      <AnswerText key={selectedAnswer.answer_id} record={selectedAnswer} evidence={thread.data?.evidence} />
      <code>{selectedAnswer.answer_id}</code>
    </Panel>}
    <EvidenceDrawer selected={selected} onClose={() => setSelected(null)} />
  </div>;
}

export function AuditScreen({ id }: { id?: string }) {
  const threads = useApiQuery(["threads"], (api) => api.threads());
  const selected = useHeld(id, threads.data?.find((thread) => thread.verdict)?.thread_id ?? threads.data?.[0]?.thread_id);
  const view = useApiQuery(["thread", selected], (api) => api.thread(selected!), { enabled: Boolean(selected) });
  const report = view.data?.audit ?? view.data?.answer?.audit;
  return <div className="page">
    <PageTitle title="Audit reports">Inspect the deterministic checks and the critic’s reasoning review.</PageTitle>
    <Panel className="padded stack">
      <div className="section-heading wrap">
        <Field label="Thread"><Select value={selected ?? ""} onChange={(event) => go("audit", event.target.value)}>
          <option value="" disabled>Choose a thread</option>
          {threads.data?.map((thread) => <option key={thread.thread_id} value={thread.thread_id}>{thread.question}</option>)}
        </Select></Field>
        {selected && <a className="text-link" href={href("ask", selected)}>Open thread</a>}
      </div>
      <ErrorMessage error={view.error ?? threads.error} />
      {!selected && threads.isSuccess && <Empty title="No threads yet" icon={ShieldCheck}>Ask a question to get an audited answer.</Empty>}
      {(selected ? view.isPending && !view.error : threads.isPending && !threads.error) && <Waiting>Loading the audit report…</Waiting>}
      {view.data && <AuditReportView pending={isActive(view.data.summary.status)} report={report} draft={view.data.draft?.markdown ?? view.data.answer?.draft?.markdown} />}
    </Panel>
  </div>;
}
