import type { AnswerSelection } from "@/api/types";
import { answerPairs } from "@/lib/selection";
import { productName } from "@/lib/format";

type Valuation = { run_id: string; valuation_date?: string };
export function Selection({ product, opening, closing, missing }: {
  product: string; opening?: Valuation; closing?: Valuation;
  missing?: (id: string) => boolean;
}) {
  return <div className="stack-small">
    <strong>{productName(product)}</strong>
    {opening && <span title={opening.run_id}>
      Opening {opening.valuation_date} · {opening.run_id.slice(-8)}
      {missing?.(opening.run_id) && ` · ${opening.run_id} is not in the current list`}
    </span>}
    {closing && <span title={closing.run_id}>
      Closing {closing.valuation_date} · {closing.run_id.slice(-8)}
      {missing?.(closing.run_id) && ` · ${closing.run_id} is not in the current list`}
    </span>}
  </div>;
}

export function AnswerRuns({ selection }: { selection: AnswerSelection }) {
  return <>
    {answerPairs(selection).map((pair) => <Selection key={pair.product} {...pair} />)}
    {selection.source === "latest" &&
      <p>No pair was selected for this question. The service used the latest eligible pair.</p>}
  </>;
}
