/** Online score rates and the §14 annotation queue. */
import { useState } from "react";
import type { OnlineMetric, OnlineQueueItem, OnlineReason, OnlineScores } from "@/api/types";
import { Chip, ErrorMessage, Field, Select, Table, Waiting } from "@/components/ui";
import { metricStatus, onlineItems, rateLabel, reasonLabels } from "@/lib/online";
import { href } from "@/route";

export function OnlineQuality({ scores, waiting, window, setWindow, error }: {
  scores?: OnlineScores;
  waiting?: number;
  window: number;
  setWindow: (window: number) => void;
  error: Error | null;
}) {
  const status = {
    unavailable: { text: "No observations", tone: "neutral" },
    met: { text: "Met", tone: "positive" },
    below: { text: "Below target", tone: "warning" },
  } as const;
  return <section className="panel padded stack" aria-label="Online quality">
    <div className="section-heading wrap">
      <div><h2>Online quality</h2>
        {waiting !== undefined && <span className="muted">{waiting} waiting for annotation</span>}
      </div>
      <Field label="Scored answers to include">
        <Select value={window} onChange={(event) => setWindow(Number(event.target.value))}>
          {[25, 100, 500].map((size) => <option key={size} value={size}>Last {size}</option>)}
        </Select>
      </Field>
    </div>
    <ErrorMessage error={error} />
    {!scores && !error && <Waiting>Loading online scores…</Waiting>}
    {scores && <>
      <p className="muted">{scores.scored} scored in window
        {scores.not_scored > 0 && <> · {scores.not_scored} scoring errors in ledger</>}</p>
      <Table label="Online evaluation pass rates">
        <thead><tr><th scope="col">Check</th><th scope="col" className="num">Pass rate</th>
          <th scope="col" className="num">Passed / checked</th><th scope="col">Threshold</th>
          <th scope="col">Result</th></tr></thead>
        <tbody>{Object.entries(scores.metrics).map(([metric, value]) => {
          const result = status[metricStatus(value)];
          return <tr key={metric}>
            <th scope="row">{reasonLabels[metric as OnlineMetric]}</th>
            <td className="num">{rateLabel(value.rate)}</td>
            <td className="num">{value.passed} / {value.total}</td>
            <td>{value.threshold === null ? "Within each class budget" : rateLabel(value.threshold)}</td>
            <td><Chip tone={result.tone}>{result.text}</Chip></td>
          </tr>;
        })}</tbody>
      </Table>
    </>}
  </section>;
}

export function OnlineAnnotation({ items, selected }: { items: OnlineQueueItem[]; selected?: string }) {
  const [filter, setFilter] = useState<OnlineReason | "">("");
  const shown = onlineItems(items, filter);
  return <section aria-label="Flagged by online evaluation" className="review-group">
    <h3 className="overline review-group-title">Flagged by online evaluation
      <span aria-hidden="true">{items.length}</span>
    </h3>
    <div className="review-online-filter">
      <Field label="Filter by online reason">
        <Select value={filter} onChange={(event) => setFilter(event.target.value as OnlineReason | "")}>
          <option value="">All reasons</option>
          {Object.entries(reasonLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </Select>
      </Field>
    </div>
    {shown.length ? <ul className="thread-list">
      {shown.map((item) => <li key={item.answer_id}>
        <a href={href("review", item.answer_id)} className="thread-link"
          aria-current={selected === item.answer_id ? "location" : undefined}>
          <span className="thread-question">{item.question}</span>
          <span className="line wrap">{item.reasons.map((reason) =>
            <Chip key={reason} tone={reason === "sampled_for_review" ? "neutral" : "warning"}>
              {reasonLabels[reason]}
            </Chip>)}</span>
        </a>
      </li>)}
    </ul> : <p className="muted review-empty">{filter ? "No answers match this reason." : "No answers are waiting."}</p>}
  </section>;
}
