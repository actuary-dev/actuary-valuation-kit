import { useState } from "react";
import { useApiQuery } from "@/api/provider";
import type { AnswerRecord, EvidenceItem, ExplorerPair, Ladder, MovementBridge, ThreadView } from "@/api/types";
import {
  AnswerDirectionalChart, BasesChart, BasisGrid, Figure, LadderChart, MovementCharts, ShockTable, Tornado, type ChartContext,
} from "@/components/ExplorerCharts";
import { Button, Empty, ErrorMessage, Field, Panel, Select, Status, Table, Waiting } from "@/components/ui";
import { readWaterfall } from "@/components/Waterfall";
import { fields, releasedBridge } from "@/lib/explorer";
import { productName, titleCase } from "@/lib/format";
import { figureName, purposeName } from "@/lib/names";
import type { FigureSelection } from "./ExploreChat";

export const views = ["Bases", "Sensitivities", "Movement", "Compare answers"] as const;
export type BoardView = typeof views[number];
export type Pin = { record: AnswerRecord; figures: FigureSelection[]; chart: boolean; chartEvidence?: EvidenceItem[] };

function Missing({ name, recorded }: { name: string; recorded: boolean }) {
  return <Panel className="explorer-chart"><Empty title={recorded ? "No recorded view" : `No ${name.toLowerCase()} evidence`}>
    {recorded ? "The sample has no recording of this selection. Choose other valuations." : "Choose a product and valuations that have completed runs."}
  </Empty></Panel>;
}

function CrossBasis({ evidence, ctx, record }: { evidence: EvidenceItem[]; ctx: ChartContext; record?: AnswerRecord | null }) {
  const lines = new Map<string, Map<string, EvidenceItem>>();
  if (record?.status !== "answered") return null;
  for (const item of releasedBridge(record, evidence)) {
    const basis = item.filters?.basis, step = item.filters?.step;
    if (!basis || !step) continue;
    const line = lines.get(step) ?? new Map();
    line.set(basis, item);
    lines.set(step, line);
  }
  if (!lines.size) return null;
  const first = [...lines.values()][0].values().next().value!;
  const scope = { thread: record.thread_id, record, runs: first.provenance.run_ids };
  return <Panel className="explorer-chart">
    <div className="explorer-chart-heading"><h3>IFRS 17 and Solvency II bridge from the answer</h3>
      <Button tone="ghost" onClick={() => ctx.ask({ id: first.evidence_id, item: first, ...scope })}>Ask about this</Button>
    </div>
    <Table label="Cross-basis bridge from the answer">
      <thead><tr><th scope="col">Bridge line</th><th scope="col" className="num">IFRS 17</th><th scope="col" className="num">Solvency II</th></tr></thead>
      <tbody>{[...lines].map(([name, line]) => <tr key={name}>
        <th scope="row">{titleCase(name)}</th>
        <td className="num"><Figure item={line.get("ifrs")} ctx={ctx} scope={{ ...scope, basis: "IFRS 17" }} /></td>
        <td className="num"><Figure item={line.get("sii")} ctx={ctx} scope={{ ...scope, basis: "Solvency II" }} /></td>
      </tr>)}</tbody>
    </Table>
  </Panel>;
}

function Bases({ scope, ctx, thread }: { scope?: ExplorerPair; ctx: ChartContext; thread?: ThreadView }) {
  const query = useApiQuery(["explorer", "bases", scope], (api) => api.bases(scope!), { enabled: !!scope });
  const bridge = thread?.answer ? releasedBridge(thread.answer, thread.evidence ?? []) : [];
  const answerRuns = fields(thread?.scope?.run_ids);
  const productRuns = new Set(Object.entries(answerRuns ?? {}).flatMap(([role, id]) =>
    role.startsWith(`${ctx.product}:`) && typeof id === "string" ? [id] : []));
  const matchingBridge = bridge.some((item) => item.provenance.run_ids.some((id) => productRuns.has(id)));
  return <div className="stack">
    {scope && query.isPending && !query.error && <Waiting>Loading basis balances…</Waiting>}
    <ErrorMessage error={query.error} />
    {scope && query.data && <div className="explorer-bases">
      <BasesChart ctx={ctx} rows={query.data.rows} />
      <BasisGrid ctx={ctx} rows={query.data.rows} />
    </div>}
    {query.data === null && <Missing name="Bases" recorded />}
    {!scope && <Empty title="Select two valuations">The grid uses the opening and closing runs for one product.</Empty>}
    {matchingBridge && <CrossBasis record={thread?.answer} evidence={bridge} ctx={ctx} />}
  </div>;
}

function AnswerSensitivity({ thread, ctx }: { thread?: ThreadView; ctx: ChartContext }) {
  const record = thread?.answer;
  if (record?.status !== "answered") return null;
  const evidence = thread?.evidence?.filter((item) => item.shape === "scalar" &&
    item.filters?.product === ctx.product &&
    item.provenance.function?.includes(".sensitivity.") && record.evidence_ids.includes(item.evidence_id)) ?? [];
  if (!evidence.length) return null;
  const scope = { record, thread: record.thread_id };
  return <Panel className="explorer-chart">
    <p className="muted">From the answer · {productName(ctx.product)}</p>
    <AnswerDirectionalChart evidence={evidence} ctx={ctx} scope={scope} />
    <Table label="Sensitivity evidence from the answer"><tbody>
      {evidence.map((item) => <tr key={item.evidence_id}><th scope="row" className="wrap-cell">{figureName(item.label)}</th>
        <td className="num"><Figure item={item} ctx={ctx} scope={scope} /></td></tr>)}
    </tbody></Table>
  </Panel>;
}

function Sensitivities({ ctx, thread }: { ctx: ChartContext; thread?: ThreadView }) {
  const query = useApiQuery(["explorer", "ladders", ctx.product], (api) => api.ladders(ctx.product), { enabled: !!ctx.product });
  const [selection, setSelection] = useState("");
  const ladders = query.data?.ladders ?? [];
  const sized = ladders.filter((ladder) => ladder.mode !== "categorical")
    .sort((a, b) => (b.series[0]?.points.length ?? 0) - (a.series[0]?.points.length ?? 0));
  const selected: Ladder | undefined = ladders.find((ladder) => ladder.id === selection) ??
    sized[0] ?? ladders[0];
  return <div className="stack">
    {ctx.product && query.isPending && !query.error && <Waiting>Loading shock and scenario evidence…</Waiting>}
    <ErrorMessage error={query.error} />
    {query.data === null && <Missing name="Sensitivities" recorded />}
    {query.data && !ladders.length && <Missing name="Sensitivity" recorded={false} />}
    {selected && <Panel className="explorer-chart">
      <Field label="Shock ladder or scenario"><Select value={selected.id} onChange={(event) => setSelection(event.target.value)}>
        {ladders.map((ladder) => <option key={ladder.id} value={ladder.id}>{titleCase(ladder.risk)} · {purposeName(ladder.label)}</option>)}
      </Select></Field>
      <LadderMeasures key={selected.id} ladder={selected} ctx={ctx} />
      <ShockTable ladder={selected} ctx={ctx} />
    </Panel>}
    <Tornado ladders={selected ? [selected, ...ladders.filter((ladder) => ladder !== selected)] : ladders} ctx={ctx} />
    <AnswerSensitivity thread={thread} ctx={ctx} />
  </div>;
}

function LadderMeasures({ ladder, ctx }: { ladder: Ladder; ctx: ChartContext }) {
  const [choices, setChoices] = useState<Record<string, string>>({});
  const groups = new Map<string, Ladder["series"]>();
  for (const series of ladder.series) {
    const group = groups.get(series.basis);
    if (group) group.push(series);
    else groups.set(series.basis, [series]);
  }
  const visible = [...groups].map(([basis, series]) => series.find((entry) =>
    entry.measure === (choices[basis] ?? ctx.active?.measure ?? ctx.active?.item?.measure)) ?? series[0]);
  return <>
    <div className="explorer-scope">{[...groups].map(([basis, series], index) => series.length > 1 &&
      <Field key={basis} label={basis}><Select value={visible[index].measure} onChange={(event) =>
        setChoices((previous) => ({ ...previous, [basis]: event.target.value }))}>
        {series.map((entry) => <option key={entry.measure} value={entry.measure}>{entry.label}</option>)}
      </Select></Field>)}</div>
    <LadderChart ladder={{ ...ladder, series: visible }} ctx={ctx} />
  </>;
}

export function answerMovement(record: AnswerRecord, evidence: EvidenceItem[] = []): MovementBridge | null {
  const waterfall = readWaterfall(record.extra?.aoc_waterfall);
  if (!waterfall) return null;
  const end = waterfall.steps.length - 1;
  return {
    basis: titleCase(waterfall.steps[0]?.basis ?? "Reserving"), label: "Analysis of change",
    measure: waterfall.measure, closes: waterfall.closes,
    steps: waterfall.steps.map((item, index) => ({
      name: index === 0 ? "Opening" : index === end ? "Closing" : item.filters?.step ?? item.label.replace(/ step movement$/, ""),
      evidence: item,
    })),
    residual: evidence.find((item) => item.filters?.step === "Unexplained" && item.measure === waterfall.measure &&
      item.provenance.run_ids.includes(waterfall.run_id)) ?? null,
  };
}

function Movement({ scope, thread, ctx }: { scope?: ExplorerPair; thread?: ThreadView; ctx: ChartContext }) {
  const query = useApiQuery(["explorer", "movement", scope], (api) => api.movement(scope!), { enabled: !!scope });
  const record = thread?.answer;
  const candidates = fields(thread?.scope?.run_ids);
  const matches = scope && candidates?.[`${scope.product}:opening_valuation`] === scope.run_a &&
    candidates[`${scope.product}:closing_valuation`] === scope.run_b;
  const fallback = record?.status === "answered" && matches ? answerMovement(record, thread?.evidence) : null;
  const bridges = query.data?.bridges ?? [];
  return <div className="stack">
    {!scope && <Empty title="Select two valuations">Choose the opening and closing valuations for one product.</Empty>}
    {scope && query.isPending && !query.error && <Waiting>Loading analysis of change…</Waiting>}
    <ErrorMessage error={query.error} />
    {query.data === null && (fallback
      ? <p className="muted">No recorded view for the selected pair. Showing the answer’s analysis of change.</p>
      : <Missing name="Movement" recorded />)}
    {query.data && !bridges.length && <Missing name="Movement" recorded={false} />}
    {!!bridges.length && <MovementCharts ctx={ctx} bridges={bridges} />}
    {record && fallback && !bridges.some((bridge) => bridge.measure === fallback.measure) &&
      <MovementCharts ctx={ctx} bridges={[fallback]} scope={{ record, thread: record.thread_id }} />}
  </div>;
}

function ComparedAnswer({ record, pin, ctx }: { record: AnswerRecord; pin?: Pin; ctx: ChartContext }) {
  const figures = pin?.figures ?? [];
  const chartEvidenceCaptured = Boolean(pin?.chartEvidence?.length);
  const query = useApiQuery(["explorer", "pinned-evidence", record.answer_id,
    figures.map(({ id }) => id), Boolean(pin?.chart), chartEvidenceCaptured], async (api) => {
    const all = new Map<string, EvidenceItem | undefined>(figures.map(({ id, item }) => [id, item]));
    if ((!figures.length || pin?.chart) && !chartEvidenceCaptured) {
      for (const id of record.evidence_ids) if (!all.has(id)) all.set(id, undefined);
    }
    return Promise.all([...all].map(async ([id, item]) => item ?? (await api.evidence(record.thread_id, id)).item));
  });
  const shown = new Set(figures.map(({ id }) => id));
  const evidence = query.data?.filter((item) => !shown.size || shown.has(item.evidence_id)) ?? [];
  const chartEvidence = pin?.chartEvidence ?? query.data ?? [];
  const chart = pin?.chart ? answerMovement(record, chartEvidence) : null;
  const crossBasis = pin?.chart && chartEvidence.some((item) => item.provenance.function?.endsWith("crossbasis.bridge"));
  const directional = pin?.chart && chartEvidence.some((item) => item.provenance.function?.endsWith("sensitivity.directional"));
  return <Panel className="explorer-chart explorer-compared">
    <h3>{record.question}</h3>
    <div className="line">{record.verdict && <Status value={record.verdict} />}
      <span className="muted">{pin ? "Pinned results" : "Answer figures"}</span></div>
    {query.isPending && !query.error && <Waiting>Loading answer evidence…</Waiting>}
    <ErrorMessage error={query.error} />
    {chart && <MovementCharts bridges={[chart]} ctx={ctx} scope={{ record, thread: record.thread_id }} />}
    {crossBasis && <CrossBasis evidence={chartEvidence} record={record} ctx={ctx} />}
    {directional && <AnswerDirectionalChart evidence={chartEvidence} ctx={ctx} scope={{ record, thread: record.thread_id }} />}
    <div className="explorer-compared-figures">
      {evidence.map((item) => <div key={item.evidence_id}><strong>{figureName(item.label)}</strong>
        <Figure item={item} ctx={ctx} scope={{ record, thread: record.thread_id }} /></div>)}
    </div>
    {query.data?.length === 0 && !chart && !crossBasis && !directional && <Empty title="No figures in this answer" />}
  </Panel>;
}

function CompareAnswers({ answers, pins, selected, ctx, remove }: {
  answers: AnswerRecord[]; pins: Pin[]; selected?: string; ctx: ChartContext; remove: (id: string) => void;
}) {
  const choices = [...new Map([...pins.map(({ record }) => record), ...answers]
    .filter((record) => record.status === "answered").map((record) => [record.answer_id, record])).values()];
  const [leftPick, setLeft] = useState("");
  const [rightPick, setRight] = useState("");
  const left = choices.find((record) => record.answer_id === leftPick) ??
    pins[0]?.record ?? choices.find((record) => record.answer_id === selected) ?? choices[0];
  const right = choices.find((record) => record.answer_id === rightPick && record.answer_id !== left?.answer_id) ??
    choices.find((record) => record.answer_id !== left?.answer_id);
  if (!choices.length) return <Empty title="No answers to compare">Answered threads appear here.</Empty>;
  return <div className="explorer-compare">
    {([{ label: "First answer", record: left, change: setLeft, other: right },
      { label: "Second answer", record: right, change: setRight, other: left }]).map(({ label, record, change, other }) => {
      const pin = pins.find((item) => item.record.answer_id === record?.answer_id);
      return <div className="stack" key={label}>
        <Field label={label}><Select value={record?.answer_id ?? ""} onChange={(event) => change(event.target.value)}>
          <option value="" disabled>Choose an answer</option>
          {choices.map((choice) => <option key={choice.answer_id} value={choice.answer_id}
            disabled={choice.answer_id === other?.answer_id}>{choice.question}</option>)}
        </Select></Field>
        {pin && <Button tone="ghost" onClick={() => remove(pin.record.answer_id)}>Remove pins</Button>}
        {record && <ComparedAnswer record={record} pin={pin} ctx={ctx} />}
        {!record && <Empty title="Another answer is needed" />}
      </div>;
    })}
  </div>;
}

export function ExploreBoard({ name, scope, ctx, thread, answers, pins, remove }: {
  name: BoardView; scope?: ExplorerPair; ctx: ChartContext; thread?: ThreadView;
  answers: AnswerRecord[]; pins: Pin[]; remove: (id: string) => void;
}) {
  if (name === "Bases") return <Bases scope={scope} thread={thread} ctx={ctx} />;
  if (name === "Sensitivities") return <Sensitivities ctx={ctx} thread={thread} />;
  if (name === "Movement") return <Movement scope={scope} thread={thread} ctx={ctx} />;
  return <CompareAnswers answers={answers} pins={pins} selected={thread?.answer?.answer_id} ctx={ctx} remove={remove} />;
}
