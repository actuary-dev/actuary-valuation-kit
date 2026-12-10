/** A waterfall plots stored values. Offsets are drawing coordinates, never reported balances (§9). */
import { formatValue, number } from "@/lib/format";
import type { Waterfall } from "@/api/types";
import { Chip, Empty, Table } from "./ui";

export function readWaterfall(value: unknown): Waterfall | null {
  if (!value || typeof value !== "object") return null;
  const candidate = value as Partial<Waterfall>;
  return Array.isArray(candidate.steps) && Array.isArray(candidate.groups) &&
    typeof candidate.closes === "boolean" && typeof candidate.max_residual === "number"
    ? candidate as Waterfall : null;
}

export function WaterfallView({ data, title }: { data: Waterfall; title: string }) {
  const values = data.steps.map((step) => step.value);
  if (values.length < 2 || values.some((value) => value == null || !Number.isFinite(value))) {
    return <Empty title="Waterfall values unavailable" />;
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
  const low = Math.min(0, ...bars.flatMap(({ from, to }) => [from, to]));
  const high = Math.max(0, ...bars.flatMap(({ from, to }) => [from, to]));
  const position = (value: number) => 100 * (value - low) / (high - low || 1);
  return <div className="stack">
    <div className="section-heading"><h3>{title}</h3><Chip tone={data.closes ? "positive" : "negative"}>
      {data.closes ? "Closes" : "Residual outside tolerance"}
    </Chip></div>
    <div className="waterfall-scroll">
      <div className="waterfall-chart" aria-hidden="true">
        {bars.map(({ from, to, amount, total }, index) => <div className="waterfall-column" key={data.steps[index].evidence_id}>
          <div className="waterfall-value">{formatValue(data.steps[index], data.steps[index].unit === "currency" ? "money_m" : undefined)}</div>
          <div className="waterfall-track">
            <div className={`waterfall-bar ${total ? "total" : amount < 0 ? "fall" : "rise-bar"}`}
              style={{ bottom: `${position(Math.min(from, to))}%`, height: `${Math.abs(position(to) - position(from))}%` }} />
            {index < bars.length - 1 && <div className="waterfall-connector" style={{ bottom: `${position(to)}%` }} />}
          </div>
          <div className="waterfall-label" title={data.steps[index].label}>{data.steps[index].label}</div>
        </div>)}
      </div>
    </div>
    <div className="line muted"><span>Largest group residual <strong>{String(data.max_residual)}</strong></span>
      <span>Largest row residual <strong>{String(data.max_row_residual)}</strong></span></div>
    <details className="inset"><summary>Stored steps and closure checks</summary>
      <Table label={title}><thead><tr><th scope="col">Step</th><th scope="col" className="num">Value</th></tr></thead>
        <tbody>{data.steps.map((step) => <tr key={step.evidence_id}><td>{step.label}</td>
          <td className="num">{formatValue(step)}</td></tr>)}</tbody></Table>
      {data.groups?.map((group, i) => <p key={i}>{Object.values(group.keys).join(" / ")} · {group.closes ? "Closes" : "Open"}
        {" · "}Residual {group.residual} · Allowed {group.allowed} · {number(group.rows)} rows</p>)}
      {data.balance !== "aoc" && <p>Release sign {data.release_sign_holds ? "holds" : "fails"} · {number(data.release_sign_violations)} violations</p>}
    </details>
  </div>;
}
