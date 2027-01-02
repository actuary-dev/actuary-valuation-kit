/** The "Online quality" panel and the "Flagged by online evaluation" queue (plan §14). */
import { useState } from "react";
import type { OnlineMetric, OnlineQueueItem, OnlineReason, OnlineScores } from "@/agents/types";
import { GROUP, item as entry, LIST, QUESTION } from "@/agents/lists";
import { Chip, ErrorMessage, Field, Panel, Select, Table, Waiting } from "@/agents/ui";
import { metricStatus, onlineItems, rateLabel, reasonLabels, thresholdLabel } from "@/agents/lib/online";
import { Go } from "@/agents/places";

export function OnlineQuality({ scores, waiting, window, setWindow, error }: {
  scores?: OnlineScores;
  waiting?: number;
  window: number;
  setWindow: (window: number) => void;
  error: Error | null;
}) {
  const status = {
    unavailable: { text: "No observations", tone: "neutral" },
    met: { text: "Met", tone: "ok" },
    below: { text: "Below target", tone: "warn" },
  } as const;
  return <Panel className="stack p-4">
    <div className="section-heading wrap">
      <div><h2 className="type-subhead">How good the answers are</h2>
        {waiting !== undefined && <span className="muted">{waiting} to look at</span>}
      </div>
      <Field label="Answers counted">
        <Select value={window} onChange={(event) => setWindow(Number(event.target.value))}>
          {[25, 100, 500].map((size) => <option key={size} value={size}>Last {size}</option>)}
        </Select>
      </Field>
    </div>
    <ErrorMessage error={error} />
    {!scores && !error && <Waiting>Loading the scores</Waiting>}
    {scores && <>
      <p className="muted">{scores.scored} {scores.scored === 1 ? "answer" : "answers"} scored
        {scores.not_scored > 0 && <> · {scores.not_scored} could not be scored</>}</p>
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
            <td>{thresholdLabel(value)}</td>
            <td><Chip tone={result.tone}>{result.text}</Chip></td>
          </tr>;
        })}</tbody>
      </Table>
    </>}
  </Panel>;
}

export function OnlineAnnotation({ items, selected }: { items: OnlineQueueItem[]; selected?: string }) {
  const [filter, setFilter] = useState<OnlineReason | "">("");
  const shown = onlineItems(items, filter);
  return <section aria-label="Flagged by the scores" className="border-b border-border">
    <h3 className={GROUP}>Flagged by the scores
      <span aria-hidden="true">{items.length}</span>
    </h3>
    <div className="px-3 pb-2">
      <Field label="Reason">
        <Select value={filter} onChange={(event) => setFilter(event.target.value as OnlineReason | "")}>
          <option value="">All reasons</option>
          {Object.entries(reasonLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </Select>
      </Field>
    </div>
    {shown.length ? <ul className={LIST}>
      {shown.map((item) => <li key={item.answer_id}>
        <Go page="review" id={item.answer_id} className={entry(selected === item.answer_id)} aria-current={selected === item.answer_id || undefined}>
          <span className={QUESTION}>{item.question}</span>
          <span className="line wrap">{item.reasons.map((reason) =>
            <Chip key={reason} tone={reason === "sampled_for_review" ? "neutral" : "warn"}>
              {reasonLabels[reason]}
            </Chip>)}</span>
        </Go>
      </li>)}
    </ul> : <p className="muted px-4 pb-3">{filter ? "No answers match this reason." : "No answers are waiting."}</p>}
  </section>;
}
