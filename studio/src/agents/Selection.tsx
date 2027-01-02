import { useState } from "react";
import { currencyOf } from "@/agents/lib/currency";
import { dateTime, number, productName } from "@/agents/lib/format";
import { purposeName, runTypeName, shortRun, tableName } from "@/agents/lib/names";
import { answerPairs, datedRuns } from "@/agents/lib/selection";
import { ToStudio } from "@/agents/places";
import { useApiQuery, useValuations } from "@/agents/provider";
import type { AnswerSelection, EngineRun } from "@/agents/types";
import { Details, Drawer, Empty, ErrorMessage, FieldBlock, Status, Waiting } from "@/agents/ui";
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

/** A run by its name, or else by the end of its ID. Pressing it says what the run was. */
export function RunRef({ id, name }: { id: string; name?: string }) {
  const [open, setOpen] = useState(false);
  return <>
    <button type="button" className={name ? "run-ref named" : "run-ref"} title={id} aria-haspopup="dialog" aria-label={name ? `${name}. Open run ${id}` : `Open run ${id}`} onClick={() => setOpen(true)}>{name || `Run ${shortRun(id)}`}</button>
    {open && <RunFacts id={id} onClose={() => setOpen(false)} />}
  </>;
}
export const RunRefs = ({ ids }: { ids: string[] }) => ids.length ? <span className="run-refs">{ids.map((id) => <RunRef key={id} id={id} />)}</span> : <>–</>;

type Valuation = { run_id: string; valuation_date?: string; purpose?: string };
export function Selection({ product, opening, closing, missing }: { product: string; opening?: Valuation; closing?: Valuation; missing?: (id: string) => boolean }) {
  return <div className="run-pair">
    <strong>{productName(product)}</strong>
    {([["Opening", opening], ["Closing", closing]] as const).map(([label, run]) => run && <span key={label}>
      <span className="run-pair-label">{label}</span>
      <span>{run.valuation_date ? dateTime(run.valuation_date) : "Date not recorded"}</span>
      <RunRef id={run.run_id} name={run.purpose && purposeName(run.purpose)} />
      {missing?.(run.run_id) && <span className="muted">{run.run_id} is not in the current list</span>}
    </span>)}
  </div>;
}

/** Why a product has no two valuations to look at, and the way to the next one. */
export function NoPair({ product, valuations }: { product: string; valuations: EngineRun[] }) {
  const [only] = datedRuns(product, valuations), name = productName(product);
  return <Empty title={only ? "One more valuation is needed" : product ? `No valuation of ${name}` : "No valuation yet"} 
    action={only ? <ToStudio screen="setup">Set up a run</ToStudio> : <ToStudio screen="home">Start on Home</ToStudio>}>
    {only ? `There is one valuation of ${name}${only.purpose ? `, “${purposeName(only.purpose)}”` : ""}. Run it again for another date or with other assumptions to see and ask what changed.`
      : "Once a run has finished, you can explore its figures here and ask about them."}</Empty>;
}

export function AnswerRuns({ selection }: { selection: AnswerSelection }) {
  const { data } = useValuations();
  const named = (run?: Valuation) => run && { ...run, purpose: data?.find((known): known is EngineRun => known.run_id === run.run_id)?.purpose };
  return <>
    {answerPairs(selection).map(({ product, opening, closing }) => <Selection key={product} product={product} opening={named(opening)} closing={named(closing)} />)}
    {selection.source === "latest" && <p className="muted">No two valuations were chosen for this question, so the latest pair was used.</p>}
  </>;
}
