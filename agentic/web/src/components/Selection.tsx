import type { AnswerSelection } from "@/api/types";
import { answerPairs } from "@/lib/selection";
import { dateTime, productName } from "@/lib/format";
import { shortRun } from "@/lib/names";
import { href } from "@/route";

/** A run by the end of its ID, with the full ID on hover and in the link. */
export function RunRef({ id }: { id: string }) {
  return <a className="run-ref" href={href("runs", id)} title={id} aria-label={`Open run ${id}`}>Run {shortRun(id)}</a>;
}
export function RunRefs({ ids }: { ids: string[] }) {
  return ids.length ? <span className="run-refs">{ids.map((id) => <RunRef key={id} id={id} />)}</span> : <>–</>;
}

type Valuation = { run_id: string; valuation_date?: string };
export function Selection({ product, opening, closing, missing }: {
  product: string; opening?: Valuation; closing?: Valuation;
  missing?: (id: string) => boolean;
}) {
  return <div className="run-pair">
    <strong>{productName(product)}</strong>
    {([["Opening", opening], ["Closing", closing]] as const).map(([label, run]) => run &&
      <span key={label} title={run.run_id}>
        <span className="run-pair-label">{label}</span>
        <span>{run.valuation_date ? dateTime(run.valuation_date) : "Date not recorded"}</span>
        <code>Run {shortRun(run.run_id)}</code>
        {missing?.(run.run_id) && <small>{run.run_id} is not in the current list</small>}
      </span>)}
  </div>;
}

export function AnswerRuns({ selection }: { selection: AnswerSelection }) {
  return <>
    {answerPairs(selection).map((pair) => <Selection key={pair.product} {...pair} />)}
    {selection.source === "latest" &&
      <p className="muted">No pair was selected for this question. The service used the latest eligible pair.</p>}
  </>;
}
