import { Search } from "lucide-react";
import { useState } from "react";
import { AnswerDirectionalChart, BasesChart, BasisGrid, ChartHeading, Figure, LadderChart, MovementCharts, ShockTable, Tornado, type ChartContext, type FigureSelection } from "@/agents/Charts";
import { EvidenceDrawer } from "@/agents/Evidence";
import { isValuation, releasedBridge } from "@/agents/lib/explorer";
import { dateTime, productName, titleCase } from "@/agents/lib/format";
import { basisName, figureName, purposeName, shortRun } from "@/agents/lib/names";
import { datedRuns, figureChoice, lastPair, selectionPayload } from "@/agents/lib/selection";
import { useDraft } from "@/agents/lib/useDraft";
import { AskFirst, go, ToStudio } from "@/agents/places";
import { Agentic, RUNS, useApi, useApiQuery, useStudioRuns, useValuations } from "@/agents/provider";
import type { AnswerRecord, EngineRun, EvidenceItem, ExplorerPair, Ladder } from "@/agents/types";
import { Button, Empty, ErrorMessage, Field, Notice, PageHeader, Panel, Select, Status, Table, Waiting } from "@/agents/ui";
import { NoPair } from "@/agents/Selection";
import { readWaterfall, WaterfallView } from "@/agents/Waterfall";
import { Who } from "@/agents/Who";
import { Segmented } from "@/components/ui";

/** The finished runs of the studio that the agents cannot read, each with the reason. */
export function LeftOut() {
  const { data } = useStudioRuns();
  const [first, ...more] = (data?.left_out ?? []).map((run) => <span key={run.name + run.reason}>“{run.name}” is not listed. {run.reason}</span>);
  return <>
    {data?.reading && <Waiting>Reading the older runs</Waiting>}
    {first && <Notice tone="info"><div className="stack-small">{first}{more.length > 0 && <details><summary>{more.length} more {more.length === 1 ? "run is" : "runs are"} not listed</summary><div className="stack-small mt-2">{more}</div></details>}</div></Notice>}
  </>;
}

/** Charts whose figures open their evidence. `ask` adds a question about the figure. */
function useFigures(product?: string, ask?: ChartContext["ask"]) {
  const [active, setActive] = useState<FigureSelection>();
  const [open, setOpen] = useState(false);
  const ctx: ChartContext = { product, active, ask, select: (figure) => { setActive(figure); setOpen(true); } };
  const drawer = <EvidenceDrawer selected={open ? active ?? null : null} onClose={() => setOpen(false)}
    actions={ask && ((item) => <Button className="self-start" icon={<Search size={15} aria-hidden="true" />} onClick={() => ask({ ...active, id: item.evidence_id, item })}>Ask about this</Button>)} />;
  return { ctx, drawer };
}

/** The charts an answer carries: what moved it, the bases side by side, and up against down. */
export function AnswerCharts({ record, evidence }: { record: AnswerRecord; evidence: EvidenceItem[] }) {
  const { ctx, drawer } = useFigures();
  if (record.status !== "answered") return null;
  const scope = { record, thread: record.thread_id };
  const moved = readWaterfall(record.extra?.aoc_waterfall);
  const lines = new Map<string, Map<string, EvidenceItem>>();
  const bridge = releasedBridge(record, evidence).filter((item) => item.filters?.basis && item.filters.step);
  for (const item of bridge) lines.set(item.filters!.step!, (lines.get(item.filters!.step!) ?? new Map<string, EvidenceItem>()).set(item.filters!.basis!, item));
  const shocks = evidence.filter((item) => item.shape === "scalar" && item.provenance.function?.includes(".sensitivity.") && record.evidence_ids.includes(item.evidence_id));
  return <>
    {moved && <div className="answer-chart"><WaterfallView data={moved} title="What moved it" /></div>}
    {bridge.length > 0 && <div className="answer-chart stack">
      <ChartHeading title="IFRS 17 and Solvency II, line by line" />
      <Table label="IFRS 17 and Solvency II, line by line">
        <thead><tr><th scope="col">Line</th><th scope="col" className="num">IFRS 17</th><th scope="col" className="num">Solvency II</th></tr></thead>
        <tbody>{[...lines].map(([name, line]) => <tr key={name}><th scope="row">{titleCase(name)}</th>
          <td className="num"><Figure item={line.get("ifrs")} ctx={ctx} scope={{ ...scope, basis: "IFRS 17" }} /></td>
          <td className="num"><Figure item={line.get("sii")} ctx={ctx} scope={{ ...scope, basis: "Solvency II" }} /></td></tr>)}</tbody>
      </Table>
    </div>}
    {shocks.length > 0 && <div className="answer-chart stack"><AnswerDirectionalChart evidence={shocks} ctx={ctx} scope={scope} />
      <details><summary>Every figure behind it</summary><Table label="Figures about the shocks"><tbody>{shocks.map((item) => <tr key={item.evidence_id}>
        <th scope="row" className="whitespace-normal">{figureName(item.label)}</th><td className="num"><Figure item={item} ctx={ctx} scope={scope} /></td></tr>)}</tbody></Table></details></div>}
    {drawer}
  </>;
}

const VIEWS = [["bases", "Bases"], ["shocks", "Shocks"], ["movement", "Movement"], ["answers", "Compare answers"]] as const;

/** The product and the two valuations of a book that the address names: `TERM,first,second`. */
export const exploring = (product: string, opening = "", closing = "") => [product, opening, closing].join(",");

/** The recorded runs of a product on charts, where every mark opens its evidence. */
export function ExploreScreen({ at }: { at: string }) {
  return <Agentic>
    <PageHeader title="Explore" subtitle="Two valuations on every basis, shock by shock and step by step. Select a figure to see where it comes from." actions={<Who />} />
    <Explore at={at} />
  </Agentic>;
}

export function Explore({ at }: { at: string }) {
  const { workspace } = useApi();
  const runs = useValuations();
  const { edit } = useDraft();
  const [view, setView] = useState<(typeof VIEWS)[number][0]>("bases");
  const [named, first, second] = at.split(",");
  const valuations = (runs.data ?? []).filter(isValuation);
  const products = [...new Set([...valuations, ...(runs.data ?? []).filter((run) => run.run_type === "Sensitivities")].flatMap((run) => run.products))].sort();
  const product = named || (valuations[0]?.products[0] ?? products[0] ?? "");
  const dated = datedRuns(product, valuations);
  // The last two, until the reader or a link names others.
  const { opening, closing } = first || second ? { opening: first, closing: second } : lastPair(product, valuations);
  const run = (id: string): EngineRun | undefined => dated.find((entry) => entry.run_id === id);
  const chosen = selectionPayload({ product, opening: run(opening), closing: run(closing) }, workspace);
  const scope = chosen && { product, run_a: chosen.opening_run_id, run_b: chosen.closing_run_id };
  const pair = chosen && { product, opening, closing };
  const { ctx, drawer } = useFigures(product, ({ item, measure, basis, runs: used = [] }) => {
    const of = item?.measure ?? measure, on = item?.basis ?? basis;
    const extra = { measure: of ?? undefined, basis: on ?? undefined };
    // A figure of one run is asked about together with the two on the page.
    const choice = [item?.provenance.run_ids ?? [], used].map((ids) => figureChoice(ids, valuations, product, extra.measure, extra.basis)).find(Boolean) ?? (view === "shocks" ? null : pair && { ...pair, ...extra });
    edit({ text: `Explain ${item ? figureName(item.label) : "this figure"} for ${productName(product)}${on && on !== "none" ? ` on the ${basisName(on)} basis` : ""}.`, choice });
    go("ask", "new");
  });
  const show = (of: string, from = "", to = "") => go("explore", exploring(of, from, to));
  const same = (entry: EngineRun) => dated.filter((other) => other.purpose === entry.purpose && other.valuation_date === entry.valuation_date).length > 1;
  const runName = (entry: EngineRun) => [purposeName(entry.purpose), (!entry.purpose || same(entry)) && `run ${shortRun(entry.run_id)}`].filter(Boolean).join(" · ");
  const dates = (id: string) => <>
    <option value="">Choose a valuation</option>
    {id && !run(id) && <option value={id}>{shortRun(id)} · not in the list</option>}
    {dated.map((entry) => <option key={entry.run_id} value={entry.run_id}>{dateTime(entry.valuation_date)} · {runName(entry)}</option>)}
  </>;
  return <>
    <ErrorMessage error={runs.error} retry={() => void runs.refetch()} />
    <Panel className="stack p-4">
      <Segmented label="What to look at" className="self-start" value={view} onChange={setView} options={VIEWS.map(([key, name]) => [key, name])} />
      {view !== "answers" && <div className="grid items-end gap-3 @3xl/main:grid-cols-3">
        <Field label="Product"><Select value={product} onChange={(event) => show(event.target.value)}>
          {!product && <option value="">No product</option>}
          {[...new Set([product, ...products].filter(Boolean))].map((code) => <option key={code} value={code}>{productName(code)}</option>)}</Select></Field>
        {view !== "shocks" && <>
          <Field label="Opening valuation"><Select value={opening} onChange={(event) => show(product, event.target.value, closing)}>{dates(opening)}</Select></Field>
          <Field label="Closing valuation"><Select value={closing} onChange={(event) => show(product, opening, event.target.value)}>{dates(closing)}</Select></Field>
        </>}
      </div>}
      {(runs.data?.length ?? 0) >= RUNS && <p className="muted" role="status">Only the last {RUNS} runs are listed.</p>}
      <LeftOut />
    </Panel>
    {runs.isPending && !runs.error && <Waiting>Loading the runs</Waiting>}
    {runs.data && (view === "answers" ? <CompareAnswers /> : view === "shocks" ? <Shocks key={product} ctx={ctx} /> : !scope ?
      <Panel>{dated.length < 2 ? <NoPair product={product} valuations={valuations} /> : run(opening) && run(closing) ?
        <Empty title="The dates are the wrong way round" action={<Button variant="primary" onClick={() => show(product, closing, opening)}>Swap them</Button>}>The opening one must be earlier than the closing one.</Empty> :
        <Empty title="Choose two valuations" action={<Button variant="primary" onClick={() => show(product)}>Use the last two</Button>}>These charts show how one product moved from an opening to a closing valuation.</Empty>}</Panel> :
      view === "bases" ? <Bases scope={scope} ctx={ctx} /> : <Movement scope={scope} ctx={ctx} />)}
    {drawer}
  </>;
}

const None = ({ title, children }: { title: string; children: string }) =>
  <Panel><Empty title={title} action={<ToStudio screen="compare">Compare the two runs</ToStudio>}>{children}</Empty></Panel>;

function Bases({ scope, ctx }: { scope: ExplorerPair; ctx: ChartContext }) {
  const { data, error, isPending } = useApiQuery(["explorer", "bases", scope], (api) => api.bases(scope));
  if (!data) return error ? <ErrorMessage error={error} /> : isPending ? <Waiting>Loading the balances</Waiting> : <None title="No balances recorded">The agents cannot read a reserve of this product from these two runs.</None>;
  return <div className="grid items-start gap-4 @5xl/main:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]"><BasesChart ctx={ctx} rows={data.rows} /><BasisGrid ctx={ctx} rows={data.rows} /></div>;
}

function Movement({ scope, ctx }: { scope: ExplorerPair; ctx: ChartContext }) {
  const { data, error, isPending } = useApiQuery(["explorer", "movement", scope], (api) => api.movement(scope));
  if (error || isPending) return error ? <ErrorMessage error={error} /> : <Waiting>Loading the movement</Waiting>;
  return data?.bridges.length ? <MovementCharts ctx={ctx} bridges={data.bridges} /> : <None title="No steps recorded">These two runs say how much changed, and not what caused it. The policies that drive the change are under Compare.</None>;
}

function Shocks({ ctx }: { ctx: ChartContext }) {
  const { data, error, isPending } = useApiQuery(["explorer", "ladders", ctx.product], (api) => api.ladders(ctx.product!), { enabled: !!ctx.product });
  const [picked, setPicked] = useState("");
  const [measures, setMeasures] = useState<Record<string, string>>({});
  if (error || (isPending && ctx.product)) return error ? <ErrorMessage error={error} /> : <Waiting>Loading the shocks</Waiting>;
  const ladders = data?.ladders ?? [];
  // The ladder with the most steps of a size says the most, so it opens first.
  const sized = ladders.filter((ladder) => ladder.mode !== "categorical").sort((a, b) => (b.series[0]?.points.length ?? 0) - (a.series[0]?.points.length ?? 0));
  const ladder: Ladder | undefined = ladders.find((entry) => entry.id === picked) ?? sized[0] ?? ladders[0];
  if (!ladder) return <Panel><Empty title="No shocks recorded" action={ctx.product ? <ToStudio screen="setup">Add a case</ToStudio> : <ToStudio screen="home">Start on Home</ToStudio>}>
    {ctx.product ? `Every run of ${productName(ctx.product)} has one case alone.` : "There is no finished run yet."} Add a case such as higher mortality to a run, and its effect shows here.</Empty></Panel>;
  const bases = new Map<string, Ladder["series"]>();
  for (const series of ladder.series) bases.set(series.basis, [...(bases.get(series.basis) ?? []), series]);
  const shown = [...bases].map(([basis, series]) => series.find((entry) => entry.measure === (measures[basis] ?? ctx.active?.measure ?? ctx.active?.item?.measure)) ?? series[0]);
  return <>
    <Panel className="stack p-4">
      <div className="grid items-end gap-3 @3xl/main:grid-cols-2 @6xl/main:grid-cols-4">
        <Field label="Shock or scenario"><Select value={ladder.id} onChange={(event) => setPicked(event.target.value)}>
          {ladders.map((entry) => <option key={entry.id} value={entry.id}>{titleCase(entry.risk)} · {purposeName(entry.label)}</option>)}</Select></Field>
        {[...bases].map(([basis, series], i) => series.length > 1 && <Field key={basis} label={basis}><Select value={shown[i].measure} onChange={(event) => setMeasures({ ...measures, [basis]: event.target.value })}>
          {series.map((entry) => <option key={entry.measure} value={entry.measure}>{entry.label}</option>)}</Select></Field>)}
      </div>
      <LadderChart ladder={{ ...ladder, series: shown }} ctx={ctx} />
      <details><summary>Every recorded shock</summary><div className="mt-3"><ShockTable ladder={ladder} ctx={ctx} /></div></details>
    </Panel>
    <Tornado ladders={[ladder, ...ladders.filter((entry) => entry !== ladder)]} ctx={ctx} />
  </>;
}

function CompareAnswers() {
  const answers = useApiQuery(["answers"], (api) => api.answers());
  const [picked, setPicked] = useState(["", ""]);
  if (!answers.data) return answers.error ? <ErrorMessage error={answers.error} /> : <Waiting>Loading the answers</Waiting>;
  const choices = answers.data.filter((record) => record.status === "answered");
  const left = choices.find((record) => record.answer_id === picked[0]) ?? choices[0];
  const right = choices.find((record) => record.answer_id === picked[1] && record !== left) ?? choices.find((record) => record !== left);
  if (!left) return <Panel><Empty title="No answer yet" action={<AskFirst />}>Ask two questions and their figures stand side by side here.</Empty></Panel>;
  return <div className="grid items-start gap-4 @4xl/main:grid-cols-2">
    {[left, right].map((record, i) => <Panel key={i} className="stack p-4">
      <Field label={i ? "Second answer" : "First answer"}><Select value={record?.answer_id ?? ""} onChange={(event) => setPicked(picked.map((id, j) => (i === j ? event.target.value : id)))}>
        {!record && <option value="">There is no other answer</option>}
        {choices.map((choice) => <option key={choice.answer_id} value={choice.answer_id} disabled={choice === (i ? left : right)}>{choice.question}</option>)}</Select></Field>
      {record && <AnswerFigures key={record.answer_id} record={record} />}
    </Panel>)}
  </div>;
}

function AnswerFigures({ record }: { record: AnswerRecord }) {
  const evidence = useApiQuery(["explorer", "answer", record.answer_id], (api) => Promise.all(record.evidence_ids.map(async (id) => (await api.evidence(record.thread_id, id)).item)));
  const { ctx, drawer } = useFigures();
  return <>
    <h2 className="type-subhead break-words">{record.question}</h2>
    {record.verdict && <div><Status value={record.verdict} /></div>}
    <ErrorMessage error={evidence.error} />
    {evidence.isPending && !evidence.error && <Waiting>Loading the figures</Waiting>}
    {evidence.data && <>
      <AnswerCharts record={record} evidence={evidence.data} />
      {evidence.data.length ? <dl className="details figures">{evidence.data.map((item) => <div key={item.evidence_id}><dt>{figureName(item.label)}</dt><dd><Figure item={item} ctx={ctx} scope={{ record, thread: record.thread_id }} /></dd></div>)}</dl> :
        <Notice tone="info"><span>This answer cites no figure.</span></Notice>}
    </>}
    {drawer}
  </>;
}
