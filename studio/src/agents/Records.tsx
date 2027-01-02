import { FileCheck2, Fingerprint } from "lucide-react";
import { useState } from "react";
import { AnswerText, EvidenceDrawer } from "@/agents/Evidence";
import { dateTime } from "@/agents/lib/format";
import { figureName } from "@/agents/lib/names";
import { AskFirst, Go } from "@/agents/places";
import { useApiQuery } from "@/agents/provider";
import { RunRefs } from "@/agents/Selection";
import { Button, Empty, ErrorMessage, input, JsonExport, link, Panel, Status, Table, Waiting } from "@/agents/ui";
import { Segmented } from "@/components/ui";

/** Every answer given, and every figure in them, to search and to export. */
export function Records({ id }: { id?: string }) {
  const answers = useApiQuery(["answers"], (api) => api.answers());
  const answer = useApiQuery(["answer", id], (api) => api.answer(id!), { enabled: !!id });
  const thread = useApiQuery(["thread", answer.data?.thread_id], (api) => api.thread(answer.data!.thread_id), { enabled: !!answer.data });
  const [search, setSearch] = useState("");
  const again = search ? <Button variant="primary" onClick={() => setSearch("")}>Clear the search</Button> : <AskFirst />;
  const [tab, setTab] = useState<"answers" | "evidence">("answers");
  const [selected, setSelected] = useState<{ thread: string; id: string } | null>(null);
  const has = (...words: unknown[]) => words.join(" ").toLowerCase().includes(search.trim().toLowerCase());
  const found = (answers.data ?? []).filter((a) => has(a.answer_id, a.thread_id, a.question, a.verdict, a.status));
  const figures = (answers.data ?? []).flatMap((record) => record.appendix.map((row) => ({ record, row })))
    .filter(({ row }) => has(row.evidence_id, row.label, row.formatted, ...row.run_ids));
  const open = answer.data;
  return <>
    {id && answer.isPending && !answer.error && <Waiting>Loading the answer</Waiting>}
    <ErrorMessage error={answer.error} />
    {open && <Panel className="stack p-4">
      <div className="flex flex-wrap items-start justify-between gap-3"><h2 className="type-title min-w-0 flex-1">{open.question}</h2><JsonExport filename={`${open.answer_id}.json`} label="this answer" value={() => open} /></div>
      <div className="flex flex-wrap items-center gap-3">{open.verdict && <Status value={open.verdict} />}<span className="muted">{dateTime(open.created_at)} · asked by {open.user_id}</span><Go className={link} page="ask" id={open.thread_id}>Open the question</Go></div>
      <AnswerText key={open.answer_id} record={open} evidence={thread.data?.evidence} />
      <code className="muted">{open.answer_id}</code>
    </Panel>}
    <Panel className="stack p-4">
      <div className="flex flex-wrap items-center gap-3">
        <Segmented label="What to list" value={tab} onChange={setTab} options={[["answers", "Answers"], ["evidence", "Figures"]]} />
        <input className={`${input} max-w-72 flex-1`} aria-label="Search" placeholder="Search" value={search} onChange={(event) => setSearch(event.target.value)} />
        <JsonExport disabled={!answers.data} filename={`avk-${tab}.json`} label="this list" value={() => (tab === "answers" ? found : figures.map(({ row, record }) => ({ ...row, thread_id: record.thread_id, answer_id: record.answer_id })))} />
      </div>
      <ErrorMessage error={answers.error} />
      {answers.isPending && !answers.error && <Waiting>Loading the answers</Waiting>}
      {tab === "answers" && (found.length ? <Table label="Answers">
        <thead><tr><th scope="col">Question</th><th scope="col">State</th><th scope="col">Checks</th><th scope="col">Date</th></tr></thead>
        <tbody>{found.map((record) => <tr key={record.answer_id}>
          <td className="whitespace-normal"><Go className={link} page="records" id={record.answer_id}>{record.question}</Go></td>
          <td><Status value={record.status} /></td><td>{record.verdict ? <Status value={record.verdict} /> : "–"}</td><td>{dateTime(record.created_at)}</td>
        </tr>)}</tbody>
      </Table> : answers.data && <Empty title={search ? "No answer matches" : "No answer yet"} icon={FileCheck2} action={again}>{search ? "Try another word." : "Ask a question and its answer is kept here."}</Empty>)}
      {tab === "evidence" && (figures.length ? <Table label="Figures in the answers">
        <thead><tr><th scope="col">Figure</th><th scope="col" className="num">Value</th><th scope="col">Runs</th></tr></thead>
        <tbody>{figures.map(({ row, record }) => <tr key={`${record.answer_id}-${row.evidence_id}`}>
          <td className="whitespace-normal"><button type="button" className={link} title={row.evidence_id} onClick={() => setSelected({ thread: record.thread_id, id: row.evidence_id })}>{figureName(row.label)}</button></td>
          <td className="num">{row.formatted}</td><td><RunRefs ids={row.run_ids} /></td>
        </tr>)}</tbody>
      </Table> : answers.data && <Empty title={search ? "No figure matches" : "No figure yet"} icon={Fingerprint} action={again}>{search ? "Try another word." : "The figures of your answers are kept here."}</Empty>)}
    </Panel>
    <EvidenceDrawer selected={selected} onClose={() => setSelected(null)} />
  </>;
}
