import { useState } from "react";
import { currencyOf } from "@/agents/lib/currency";
import { dateTime, number, productName } from "@/agents/lib/format";
import { runTypeName, shortRun, tableName } from "@/agents/lib/names";
import { answerPairs } from "@/agents/lib/selection";
import { useApiQuery } from "@/agents/provider";
import type { AnswerSelection } from "@/agents/types";
import { Details, Drawer, ErrorMessage, FieldBlock, Status, Waiting } from "@/agents/ui";
import { WaterfallView } from "@/agents/Waterfall";

/** What an agent's run valued and with what, and how its service margin moved if it has one. */
function RunFacts({ id, onClose }: { id: string; onClose: () => void }) {
  const { data: run, error, refetch } = useApiQuery(["run", id], (api) => api.run(id));
  const margin = run?.run_type === "IFRS17" && run.tables.some((table) =>
    table.name.toLowerCase() === "ifrs17_rollforward" || table.columns.some((column) => column.measures?.includes("ifrs.csm_bridge")));
  const moved = useApiQuery(["rollforward", id], (api) => api.rollforward(id), { enabled: margin });
  const currency = currencyOf([run]);
  return <Drawer open onClose={onClose} title={run ? `${runTypeName(run.run_type)}, ${run.products.map(productName).join(", ")}` : "Run"} description={id}>
    <ErrorMessage error={error} retry={() => void refetch()} />
    {!run && !error && <Waiting>Loading the run</Waiting>}
    {run && <>
      <Status value={run.status} />
      <Details fields={[
        ["Valuation date", run.valuation_date && dateTime(run.valuation_date)],
        ["Kind", run.kind === "saved_reference" ? "Saved reference" : "Engine run"],
        ["Currency", currency === "$" ? "Not recorded, shown as $" : currency],
        ["Results", run.tables.map((table) => <div key={table.name} title={`${table.name} · SHA-256 ${table.sha256}`}>{tableName(table.name)}: {number(table.rows)} rows</div>)],
      ]} />
      {moved.data && <div className="answer-chart"><WaterfallView data={moved.data} title="How the service margin moved" /></div>}
      <ErrorMessage error={moved.error} />
      {run.settings && Object.keys(run.settings).length > 0 && <details><summary>Settings of the run</summary><FieldBlock value={run.settings} /></details>}
    </>}
  </Drawer>;
}

/** A run by the end of its ID. Pressing it says what the run was. */
export function RunRef({ id }: { id: string }) {
  const [open, setOpen] = useState(false);
  return <>
    <button type="button" className="run-ref" title={id} aria-haspopup="dialog" aria-label={`Open run ${id}`} onClick={() => setOpen(true)}>Run {shortRun(id)}</button>
    {open && <RunFacts id={id} onClose={() => setOpen(false)} />}
  </>;
}
export const RunRefs = ({ ids }: { ids: string[] }) => ids.length ? <span className="run-refs">{ids.map((id) => <RunRef key={id} id={id} />)}</span> : <>–</>;

type Valuation = { run_id: string; valuation_date?: string };
export function Selection({ product, opening, closing, missing }: { product: string; opening?: Valuation; closing?: Valuation; missing?: (id: string) => boolean }) {
  return <div className="run-pair">
    <strong>{productName(product)}</strong>
    {([["Opening", opening], ["Closing", closing]] as const).map(([label, run]) => run && <span key={label}>
      <span className="run-pair-label">{label}</span>
      <span>{run.valuation_date ? dateTime(run.valuation_date) : "Date not recorded"}</span>
      <RunRef id={run.run_id} />
      {missing?.(run.run_id) && <span className="muted">{run.run_id} is not in the current list</span>}
    </span>)}
  </div>;
}

export function AnswerRuns({ selection }: { selection: AnswerSelection }) {
  return <>
    {answerPairs(selection).map((pair) => <Selection key={pair.product} {...pair} />)}
    {selection.source === "latest" && <p className="muted">No two valuations were chosen for this question, so the latest pair was used.</p>}
  </>;
}
