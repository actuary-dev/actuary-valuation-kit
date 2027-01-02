import { Fingerprint, MessageSquarePlus } from "lucide-react";
import { useRef, useState, type ReactNode } from "react";
import type { AnswerRecord, BasisRow, EvidenceItem, Ladder, MovementBridge, ShockPoint } from "@/agents/types";
import { Button, Chip, Empty, Panel, Table } from "@/agents/ui";
import { MovementLegend, residual, waterfallAxisRange } from "@/agents/Waterfall";
import { axisNote, scaleNote, useCurrency } from "@/agents/lib/currency";
import { formatValue, titleCase } from "@/agents/lib/format";
import { figureName } from "@/agents/lib/names";
import { equivalentFigure, formatShock } from "@/agents/lib/explorer";

/** A figure on a chart, with what the chart knows about it. */
export type FigureSelection = {
  id: string; item?: EvidenceItem; thread?: string; record?: AnswerRecord;
  product?: string; basis?: string; measure?: string; column?: string | null; runs?: string[];
};
export type ChartContext = {
  product?: string; active?: FigureSelection; select: (selection: FigureSelection) => void;
  ask?: (selection: FigureSelection) => void;
};
export type Scope = Pick<FigureSelection, "basis" | "measure" | "column" | "runs" | "thread" | "record">;

function figure(item: EvidenceItem, ctx: ChartContext, scope?: Scope): FigureSelection {
  return { id: item.evidence_id, item, product: item.filters?.product ?? ctx.product, ...scope };
}

function selected(item: EvidenceItem, ctx: ChartContext) {
  return item.evidence_id === ctx.active?.id || Boolean(ctx.active?.item && equivalentFigure(item, ctx.active.item));
}

export function Figure({ item, ctx, scope, children, raw = false }: {
  item?: EvidenceItem | null; ctx: ChartContext; scope?: Scope; children?: ReactNode; raw?: boolean;
}) {
  if (!item) return <span className="muted" title="Not recorded">n/a</span>;
  const value = item.value == null ? "Unavailable" : raw ? residual(item.value) : formatValue(item);
  return <button type="button" className="evidence-chip" data-figure-active={selected(item, ctx) || undefined}
    aria-label={`${figureName(item.label)}, ${value}, open evidence`} onClick={() => ctx.select(figure(item, ctx, scope))}>{children ?? <>{item.value === 0 && !raw ? "–" : value} <Fingerprint size={12} aria-hidden="true" /></>}</button>;
}

function AskChart({ item, ctx, scope, label = "Ask about this" }: {
  item: EvidenceItem; ctx: ChartContext; scope?: Scope; label?: string;
}) {
  const { ask } = ctx;
  return ask && <Button variant="ghost" size="sm" icon={<MessageSquarePlus size={14} aria-hidden="true" />} onClick={() => ask(figure(item, ctx, scope))}>{label}</Button>;
}

export function ChartHeading({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="section-heading"><h3 className="type-subhead">{title}</h3>{children}</div>;
}

/** The ends of a bar list's shared scale. */
function Scale({ limit, unit }: { limit: number; unit: EvidenceItem["unit"] }) {
  const end = (value: number) => formatValue({ value, unit }, unit === "currency" ? "money_m" : undefined);
  return <div className="chart-scale" aria-hidden="true"><span>{end(-limit)}</span><span>0</span><span>{end(limit)}</span></div>;
}

function DivergingBar({ item, limit, ctx, scope }: {
  item: EvidenceItem; limit: number; ctx: ChartContext; scope?: Scope;
}) {
  if (item.value == null) return <Figure item={item} ctx={ctx} scope={scope} />;
  // CSS dimensions only. The visible value is the API evidence.
  const width = Math.abs(item.value) / limit * 50;
  const left = item.value < 0 ? 50 - width : 50;
  return <div className="chart-diverging">
    <span className="chart-bar-track" aria-hidden="true">
      <span className={item.value < 0 ? "fall" : "rise"}
        style={{ left: `${left}%`, width: `${width}%` }} />
    </span>
    <Figure item={item} ctx={ctx} scope={scope} />
  </div>;
}

export function AnswerDirectionalChart({ evidence, ctx, scope }: {
  evidence: EvidenceItem[]; ctx: ChartContext; scope?: Scope;
}) {
  const directional = evidence.filter((item) => item.value != null &&
    item.provenance.function?.endsWith("sensitivity.directional"));
  if (!directional.length) return null;
  const limit = Math.max(...directional.map((item) => Math.abs(item.value!))) || 1;
  const ratio = evidence.find((item) => item.value != null &&
    item.provenance.function?.endsWith("sensitivity.asymmetry_ratio") &&
    item.provenance.run_ids.join() === directional[0].provenance.run_ids.join());
  const title = ratio?.value == null ? "Directional changes from the answer" :
    ratio.value < 1 ? "The downward shock had a smaller effect" :
      ratio.value > 1 ? "The downward shock had a larger effect" : "The two directions had equal effects";
  return <div className="stack">
    <ChartHeading title={title}><AskChart item={directional[0]} ctx={ctx} scope={scope} /></ChartHeading>
    <div className="chart-bar-list">{directional.map((item) => <div key={item.evidence_id}>
      <strong>{titleCase(item.filters?.stress ?? item.label)}</strong>
      <DivergingBar item={item} limit={limit} ctx={ctx} scope={scope} />
    </div>)}</div>
    <Scale limit={limit} unit={directional[0].unit} /><MovementLegend balance={false} />
  </div>;
}

function rowScope(row: BasisRow) {
  return { measure: row.measure, basis: row.basis, column: row.column,
    runs: [...new Set([...(row.opening?.provenance.run_ids ?? []), ...(row.closing?.provenance.run_ids ?? [])])] };
}

export function BasesChart({ rows, ctx }: { rows: BasisRow[]; ctx: ChartContext }) {
  const headline = new Map<string, BasisRow>();
  for (const row of rows) {
    // Per-policy book ratios stay in the table: they are not on the totals' scale.
    if (row.movement?.value == null || row.movement.unit !== "currency" || row.per_policy) continue;
    const earlier = headline.get(row.basis);
    if (!earlier || ["ifrs.csm_bridge", "capital.total"].includes(row.measure)) headline.set(row.basis, row);
  }
  const plotted = [...headline.values()];
  const limit = Math.max(...plotted.map((row) => Math.abs(row.movement!.value!))) || 1;
  const rise = plotted.some((row) => row.movement!.value! > 0);
  const fall = plotted.some((row) => row.movement!.value! < 0);
  const title = rise && fall ? "The bases moved in opposite directions" :
    rise ? "Measured balances rose" : fall ? "Measured balances fell" : "Reported movements were zero";
  if (!plotted.length) return null;
  return <Panel className="stack p-4">
    <ChartHeading title={title}>
      <AskChart item={plotted[0].movement!} ctx={ctx} scope={rowScope(plotted[0])} />
    </ChartHeading>
    <p className="muted">{rise || fall ? "Movement in one headline measure for each basis, on a shared scale." :
      "Both runs give the same balances before any shock. What a shock changes is under Shocks."}</p>
    <div className="chart-bar-list">{plotted.map((row) => <div key={row.measure}>
      <strong>{row.basis}</strong><span className="muted">{row.label}</span>
      <DivergingBar item={row.movement!} limit={limit} ctx={ctx} scope={rowScope(row)} />
    </div>)}</div>
    <Scale limit={limit} unit="currency" /><MovementLegend balance={false} />
  </Panel>;
}

export function BasisGrid({ rows, ctx }: { rows: BasisRow[]; ctx: ChartContext }) {
  const groups = new Map<string, BasisRow[]>();
  for (const row of rows) {
    const group = groups.get(row.basis);
    if (group) group.push(row);
    else groups.set(row.basis, [row]);
  }
  return <Table label="Basis balances and movements">
    <thead><tr><th scope="col">Measure</th>{["Opening", "Closing", "Movement", "Movement %"].map((name) =>
      <th key={name} scope="col" className="num">{name}</th>)}</tr></thead>
    {[...groups].map(([basis, values]) => <tbody key={basis}>
      <tr className="chart-group"><th colSpan={5} scope="rowgroup">{basis}</th></tr>
      {values.map((row) => <tr key={row.measure}><th scope="row" className="whitespace-normal">
        {row.label}{row.note && <small>{row.note}</small>}</th>
        {[row.opening, row.closing, row.movement, row.percentage].map((item, index) =>
          <td key={index} className="num"><Figure item={item} ctx={ctx} scope={rowScope(row)} /></td>)}
      </tr>)}
    </tbody>)}
  </Table>;
}

const toPercent = (offset: number, span: number) => `${100 * offset / span}%`;
const normalStep = (name: string) => name.toLowerCase().replaceAll("_", " ");
const movementAxis = (bridges: MovementBridge[]) => ["opening", ...new Set(bridges.flatMap((bridge) =>
  bridge.steps.slice(1, -1).map(({ name }) => normalStep(name)))), "closing"];

export function MovementCharts({ bridges, ctx, scope }: { bridges: MovementBridge[]; ctx: ChartContext; scope?: Scope }) {
  const [hovered, setHovered] = useState<string>();
  const tracks = useRef(new Map<string, HTMLDivElement>());
  const axis = movementAxis(bridges);
  const currency = useCurrency(bridges.flatMap((bridge) => bridge.steps.map(({ evidence }) => evidence)));
  if (!bridges.length) return null;
  return <div className="chart-multiples" role="region" aria-label="Aligned movement charts">
      <div className="line chart-foot"><MovementLegend /><span className="muted">{scaleNote(currency)} Select a value for its evidence.</span></div>
      {bridges.map((bridge) => {
        if (bridge.steps.length < 2 || bridge.steps.some(({ evidence }) => evidence.value == null)) return null;
        let cursor = 0;
        const bars = bridge.steps.map(({ name, evidence, column }, index) => {
          const total = index === 0 || index === bridge.steps.length - 1;
          const start = total ? 0 : cursor;
          cursor = start + evidence.value!;
          return { name: index === 0 ? "opening" : total ? "closing" : normalStep(name),
            evidence, column, start, end: cursor, total };
        });
        const { low, high } = waterfallAxisRange(bars.map(({ end }) => end));
        const baseline = Math.min(high, Math.max(low, 0));
        const largest = bars.slice(1, -1).filter((bar) => bar.evidence.value !== 0)
          .sort((a, b) => Math.abs(b.evidence.value!) - Math.abs(a.evidence.value!))[0];
        const title = largest ? `${titleCase(largest.name)} was the largest step` : "Recorded movement steps";
        const local = { ...scope, basis: bridge.basis, measure: bridge.measure };
        return <section className="chart-movement" key={bridge.measure}>
          <ChartHeading title={title}><AskChart item={bars[0].evidence} ctx={ctx} scope={local} /></ChartHeading>
          <div className="line"><strong>{bridge.label}</strong><Chip>{bridge.basis}</Chip>
            {bridge.closes != null && <Chip tone={bridge.closes ? "ok" : "bad"}>{bridge.closes ? "Closes" : "Outside tolerance"}</Chip>}
            {baseline !== 0 && <span className="muted">{axisNote}</span>}
          </div>
          <div className="chart-axis-scroll" role="region" aria-label={`${bridge.label} step axis`} tabIndex={0}
            ref={(element) => {
              if (element) tracks.current.set(bridge.measure, element);
              else tracks.current.delete(bridge.measure);
            }} onScroll={(event) => {
              const position = event.currentTarget.scrollLeft;
              for (const track of tracks.current.values()) {
                if (track.scrollLeft !== position) track.scrollLeft = position;
              }
            }}>
          <div style={{ minWidth: `${axis.length * 78}px` }}>
          <div className="chart-steps" style={{ gridTemplateColumns: `repeat(${axis.length}, minmax(0, 1fr))` }}>
            {axis.map((name) => {
              const bar = bars.find((entry) => entry.name === name);
              const active = hovered === name;
              if (!bar) return <div key={name} className="chart-step" data-linked={active || undefined} />;
              const from = bar.total ? baseline : bar.start;
              return <div key={name} className="chart-step" data-linked={active || undefined}
                onPointerEnter={() => setHovered(name)} onPointerLeave={() => setHovered(undefined)}
                onFocus={() => setHovered(name)} onBlur={() => setHovered(undefined)}>
                <div className="chart-step-plot" aria-hidden="true">
                  <span className={bar.total ? "total" : bar.end < from ? "fall" : "rise"}
                    style={{ bottom: toPercent(Math.min(from, bar.end) - low, high - low),
                      height: toPercent(Math.abs(bar.end - from), high - low) }} />
                </div>
                <Figure item={bar.evidence} ctx={ctx} scope={{ ...local, column: bar.column }}>
                  {formatValue(bar.evidence, bar.evidence.unit === "currency" ? "money_m" : undefined)}
                </Figure>
              </div>;
            })}
          </div>
          <div className="chart-step-names" style={{ gridTemplateColumns: `repeat(${axis.length}, minmax(0, 1fr))` }}>
            {axis.map((step) => <span key={step}>{titleCase(step)}</span>)}
          </div>
          </div>
          </div>
          <div className="line chart-residual"><strong>Residual</strong>
            <Figure item={bridge.residual} ctx={ctx} scope={local} raw /></div>
        </section>;
      })}
  </div>;
}

type Point = { point: ShockPoint; x: number; y: number };
const palette = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)"];
const isSized = (point: ShockPoint) => point.shock !== null && point.change.value != null;

export function LadderChart({ ladder, ctx }: { ladder: Ladder; ctx: ChartContext }) {
  const points = ladder.series.flatMap((series) => series.points.filter(isSized));
  if (!points.length) return <Empty title="Shock sizes unavailable">The recorded scenario changes are listed below.</Empty>;
  const maxX = Math.max(...points.map(({ shock }) => Math.abs(shock!))) || 1;
  const maxY = Math.max(...points.map(({ change }) => Math.abs(change.value!))) || 1;
  const series = ladder.series.map((entry, index) => {
    const sized = entry.points.filter(isSized);
    const line = (down: boolean): Point[] => sized.filter((point) => (point.shock! < 0) === down)
      .map((point) => ({ point, x: 8 + 84 * Math.abs(point.shock!) / maxX,
        y: 50 - 40 * (down ? -point.change.value! : point.change.value!) / maxY }))
      .sort((a, b) => a.x - b.x);
    return { entry, color: palette[index % palette.length], up: line(false), down: line(true) };
  });
  // The finding names its measure: the bases can respond differently to the same shock.
  const named = ladder.series.flatMap((entry) => entry.pairs.map((pair) => ({ entry, pair })))
    .find(({ pair }) => pair.ratio?.value != null);
  const ratio = named?.pair.ratio?.value;
  const title = ratio == null || !named ? "Recorded changes by shock size" :
    `${named.entry.label}: ${ratio < 1 ? "the downward shock had a smaller effect" :
      ratio > 1 ? "the downward shock had a larger effect" : "the two directions had equal effects"}`;
  return <div className="stack">
    <ChartHeading title={title}>
      <AskChart item={points[0].change} ctx={ctx} scope={series.find(({ entry }) => entry.points.includes(points[0]))?.entry} />
    </ChartHeading>
    <p className="muted">Solid lines are upward shocks. Dashed lines are downward shocks, mirrored so the two can be compared. The table has the signed changes.</p>
    <div className="chart-ladder-plot" role="group" aria-label="Mirrored shock ladder">
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <path d="M8 5V95 M8 50H95" stroke="var(--border-strong)" fill="none" vectorEffect="non-scaling-stroke" />
        {series.flatMap(({ color, up, down, entry }) => [up, down].map((line, index) => line.length > 0 &&
          <polyline key={`${entry.measure}-${index}`} fill="none" stroke={color} strokeWidth="2"
            strokeDasharray={index ? "5 4" : undefined} vectorEffect="non-scaling-stroke"
            points={["8,50", ...line.map(({ x, y }) => `${x},${y}`)].join(" ")} />))}
      </svg>
      <span className="chart-ladder-label top">{formatValue({ value: maxY, unit: points[0].change.unit }, points[0].change.unit === "currency" ? "money_m" : undefined)}</span>
      <span className="chart-ladder-label zero">0</span>
      <span className="chart-ladder-label end">{formatShock(maxX)} shock</span>
      {series.flatMap(({ up, down, color, entry }) => [...up, ...down].map(({ point, x, y }) =>
        <div key={`${entry.measure}:${point.run_id}:${point.shock}`} className="chart-plot-point"
          style={{ left: `${x}%`, top: `${y}%`, color }}>
          <Figure item={point.change} ctx={ctx} scope={entry}><span className="chart-dot" />
            <span className="sr-only">{entry.basis} {formatShock(point.shock)}</span></Figure>
        </div>))}
    </div>
    <ul className="chart-legend">{series.map(({ entry, color }) => <li key={entry.measure}><i style={{ background: color }} />{entry.basis}</li>)}</ul>
    <Table label="Directional sensitivity and curvature">
      <thead><tr>{["Basis", "Shock", "Up", "Down", "Asymmetry", "Convexity", "Duration"].map((label, index) =>
        <th scope="col" key={label} className={index > 0 ? "num" : undefined}>{label}</th>)}</tr></thead>
      <tbody>{ladder.series.flatMap((entry) => entry.pairs.map((pair) =>
        <tr key={`${entry.measure}:${pair.size}`}><th scope="row">{entry.basis}</th><td className="num">{formatShock(pair.size)}</td>
          {[pair.up, pair.down, pair.ratio, pair.convexity, pair.duration].map((item, index) =>
            <td key={index} className="num"><Figure item={item} ctx={ctx} scope={entry} /></td>)}</tr>))}
      </tbody>
    </Table>
  </div>;
}

export function ShockTable({ ladder, ctx }: { ladder: Ladder; ctx: ChartContext }) {
  return <Table label="All recorded shock results">
    <thead><tr><th scope="col">Measure</th><th scope="col">Case / shock</th>
      <th scope="col" className="num">Base</th><th scope="col" className="num">Change</th></tr></thead>
    <tbody>{ladder.series.flatMap((entry) => entry.points.map((point) =>
      <tr key={`${entry.measure}:${point.run_id}:${point.case}:${point.shock}`}><th scope="row" className="whitespace-normal">{entry.label}</th>
        <td>{point.case === "Base" ? formatShock(point.shock) : point.case}</td>
        <td className="num"><Figure item={entry.base} ctx={ctx} scope={entry} /></td>
        <td className="num"><Figure item={point.change} ctx={ctx} scope={entry} /></td>
      </tr>))}
    </tbody>
  </Table>;
}

export function Tornado({ ladders, ctx }: { ladders: Ladder[]; ctx: ChartContext }) {
  const basis = ladders[0]?.series[0];
  if (!basis) return null;
  const byRisk = new Map<string, { points: ShockPoint[]; series: typeof basis }>();
  for (const ladder of ladders) {
    const series = ladder.series.find((entry) => entry.measure === basis.measure && entry.base.evidence_id === basis.base.evidence_id);
    if (!series || byRisk.has(ladder.risk)) continue;
    const ordered = series.points.filter((point) => point.change.value != null)
      .sort((a, b) => Math.abs(b.shock ?? 0) - Math.abs(a.shock ?? 0));
    if (ordered.length) byRisk.set(ladder.risk, {
      points: ordered.filter((point) => Math.abs(point.shock ?? 0) === Math.abs(ordered[0].shock ?? 0)), series,
    });
  }
  if (byRisk.size < 2) return null;
  const size = (points: ShockPoint[]) => Math.max(...points.map(({ change }) => Math.abs(change.value!)));
  const ordered = [...byRisk].sort(([, a], [, b]) => size(b.points) - size(a.points));
  const limit = size(ordered.flatMap(([, row]) => row.points)) || 1;
  return <Panel className="stack p-4"><ChartHeading title={`${titleCase(ordered[0][0])} had the largest recorded effect`}>
    <AskChart item={ordered[0][1].points[0].change} ctx={ctx} scope={basis} />
  </ChartHeading>
    <p className="muted">{basis.label}, at the largest recorded shock for each risk.</p>
    <div className="chart-bar-list">{ordered.map(([risk, { points, series }]) => <div key={risk}>
      <strong>{titleCase(risk)}</strong>
      {points.map((point) => <div key={`${point.case}:${point.run_id}:${point.shock}`}>
        <span className="muted">{point.shock === null ? point.case : formatShock(point.shock)}</span>
        <DivergingBar item={point.change} limit={limit} ctx={ctx} scope={series} />
      </div>)}
    </div>)}</div>
    <Scale limit={limit} unit={basis.base.unit} /><MovementLegend balance={false} />
  </Panel>;
}
