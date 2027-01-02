/** A waterfall plots stored values. Offsets are drawing coordinates, never reported balances (§9). */
import { formatValue, number } from "@/agents/lib/format";
import type { Waterfall } from "@/agents/types";
import { figureName, tableValue } from "@/agents/lib/names";
import { axisNote, scaleNote, useCurrency } from "@/agents/lib/currency";
import { Chip, Empty, Hint, Table } from "@/agents/ui";

/** Residuals can be far below a cent: keep three significant digits. */
export const residual = (value: number) => value === 0 ? "0" : Math.abs(value) < 0.005 ? value.toExponential(2) : number(value, 2);

export function readWaterfall(value: unknown): Waterfall | null {
  if (!value || typeof value !== "object") return null;
  const candidate = value as Partial<Waterfall>;
  return Array.isArray(candidate.steps) && Array.isArray(candidate.groups) &&
    typeof candidate.closes === "boolean" && typeof candidate.max_residual === "number"
    ? candidate as Waterfall : null;
}

export function waterfallAxisRange(levels: readonly number[]) {
  const low = Math.min(...levels);
  const high = Math.max(...levels);
  const padding = (high - low || Math.abs(low) || 1) * 0.1;
  return { low: low - padding, high: high + padding };
}

/** The colours every movement chart uses. A rise in a liability is not good news, so neither is green. */
export function MovementLegend({ balance = true }: { balance?: boolean }) {
  return <ul className="chart-legend" aria-label="Chart colours">
    {balance && <li><i className="total" />Balance</li>}<li><i className="rise" />Increase</li><li><i className="fall" />Decrease</li>
  </ul>;
}

export function WaterfallView({ data, title }: { data: Waterfall; title: string }) {
  const currency = useCurrency(data.steps);
  const values = data.steps.map((step) => step.value);
  if (values.length < 2 || values.some((value) => value == null || !Number.isFinite(value))) {
    return <Empty title="No waterfall for this answer">Some of its stored steps have no value.</Empty>;
  }
  // Use a common drawing scale. Movement endpoints come from the signed stored steps.
  let cursor = 0;
  const bars = values.map((value, index) => {
    const amount = value as number;
    const total = index === 0 || index === values.length - 1;
    const from = total ? 0 : cursor;
    const to = from + amount;
    cursor = to;
    return { from, to, amount, total };
  });
  const { low, high } = waterfallAxisRange(bars.map(({ to }) => to));
  const baseline = Math.min(high, Math.max(low, 0));
  const axisBreak = baseline !== 0;
  const position = (value: number) => 100 * (value - low) / (high - low);
  return <div className="stack">
    <div className="section-heading"><h3>{title}</h3><Chip tone={data.closes ? "ok" : "bad"}>
      {data.closes ? "Closes" : "Residual outside tolerance"}
    </Chip></div>
    <div className="waterfall-scroll">
      <div className="waterfall-chart" aria-hidden="true">
        {bars.map(({ from, to, amount, total }, index) => {
          const start = total ? baseline : from;
          const step = data.steps[index];
          return <Hint key={step.evidence_id} text={<><strong>{figureName(step.label)}</strong><br />{formatValue(step)}</>}>
            <div className="waterfall-column">
            <div className="waterfall-value">{formatValue(step, step.unit === "currency" ? "money_m" : undefined)}</div>
            <div className="waterfall-track">
              {index === 0 && <div className="waterfall-axis">
                {axisBreak && <span className="waterfall-axis-break" style={{ bottom: `${position(baseline)}%` }} />}
              </div>}
              {!axisBreak && <div className="waterfall-zero" style={{ bottom: `${position(0)}%` }} />}
              <div className={`waterfall-bar ${total ? "total" : amount < 0 ? "fall" : "rise"}`}
                style={{ bottom: `${position(Math.min(start, to))}%`, height: `${Math.abs(position(to) - position(start))}%` }} />
              {index < bars.length - 1 && <div className="waterfall-connector" style={{ bottom: `${position(to)}%` }} />}
            </div>
            <div className="waterfall-label">{figureName(step.label)}</div>
          </div></Hint>;
        })}
      </div>
    </div>
    <div className="line chart-foot"><MovementLegend />
      {axisBreak && <span className="muted">{axisNote}</span>}
      {data.steps[0].unit === "currency" && <span className="muted">{scaleNote(currency)}</span>}</div>
    <div className="line muted"><span>Largest group residual <strong>{residual(data.max_residual)}</strong></span>
      <span>Largest row residual <strong>{residual(data.max_row_residual)}</strong></span></div>
    <details className="inset"><summary>Stored steps and closure checks</summary>
      <Table label={title}><thead><tr><th scope="col">Step</th><th scope="col" className="num">Value</th></tr></thead>
        <tbody>{data.steps.map((step) => <tr key={step.evidence_id}><td>{figureName(step.label)}</td>
          <td className="num">{tableValue(step)}</td></tr>)}</tbody></Table>
      {data.groups?.map((group, i) => <p key={i}>{Object.values(group.keys).join(" / ")} · {group.closes ? "Closes" : "Open"}
        {" · "}Residual {residual(group.residual)} · Allowed {residual(group.allowed)} · {number(group.rows)} rows</p>)}
      {data.balance !== "aoc" && <p>Release sign {data.release_sign_holds ? "holds" : "fails"} · {number(data.release_sign_violations)} violations</p>}
    </details>
  </div>;
}
