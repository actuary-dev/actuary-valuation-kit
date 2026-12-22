import { ArrowLeftRight, Database, Fingerprint, Search } from "lucide-react";
import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useApi, useApiQuery } from "@/api/provider";
import type { EvidenceItem, Measure, Run, RunFilters, RunType } from "@/api/types";
import { EvidenceDrawer } from "@/components/Evidence";
import { WaterfallView, readWaterfall } from "@/components/Waterfall";
import {
  Button, Chip, DataBlock, Details, Empty, ErrorMessage, Field, Notice, PageTitle, Panel, Select,
  Status, Table, Waiting, preserveFocus,
} from "@/components/ui";
import { formatValue, number, productName } from "@/lib/format";
import { href } from "@/route";

const runTypes: RunType[] = ["Valuation", "Sensitivities", "StressCapital", "IFRS17", "TechnicalProvisions"];
function runLabel(run: Run) {
  return "purpose" in run ? run.purpose || run.run_id : `${run.products.join(", ")} · ${run.mode}`;
}
type Selection = { id: string; item: EvidenceItem };

// The live semantic layer names a measure in its description; recorded catalogues may carry a label.
function measureName(item: Measure) { return item.label ?? item.description ?? item.key; }

function Figure({ item, onSelect }: { item: EvidenceItem; onSelect: (selection: Selection) => void }) {
  return <button type="button" className="evidence-chip" onClick={(event) => {
    preserveFocus(event.currentTarget); onSelect({ id: item.evidence_id, item });
  }} aria-label={`${item.label}, ${formatValue(item)}, open evidence`}>{formatValue(item)}<Fingerprint size={13} /></button>;
}

function RunDetails({ id, run }: { id: string; run?: Run }) {
  const details = useApiQuery(["run", id], (api) => api.run(id));
  const showCsm = details.data?.run_type === "IFRS17" && details.data.tables.some((table) =>
    table.name.toLowerCase() === "ifrs17_rollforward" ||
    table.columns.some((column) => column.measures?.includes("ifrs.csm_bridge")));
  const bridge = useApiQuery(["rollforward", id, "csm"], (api) => api.rollforward(id), { enabled: showCsm });
  const [columnQuery, setColumnQuery] = useState("");
  const needle = columnQuery.trim().toLowerCase();
  const view = details.data;
  return <Panel className="padded stack">
    <div className="section-heading wrap"><div><div className="overline">Run detail</div><h2>{run ? runLabel(run) : id}</h2></div>
      {view && <Status value={view.status} />}</div>
    <ErrorMessage error={details.error} />
    {details.isPending && <Waiting>Loading run details…</Waiting>}
    {view && <>
      <Details fields={[
        ["Run ID", view.run_id], ["Kind", view.kind], ["Valuation date", view.valuation_date],
        ["Products", view.products.map(productName).join(", ")], ["Run type", view.run_type],
        ["Engine build", run && "engine_build" in run ? run.engine_build : null],
        ["Assumption set", run && "assumption_set_id" in run ? run.assumption_set_id : null],
      ]} />
      {view.settings && Object.keys(view.settings).length > 0 && <details className="inset"><summary>Run settings</summary>
        <DataBlock value={view.settings} /></details>}
      <div className="section-heading wrap"><h3>Output columns</h3><label className="search-box"><Search size={16} />
        <input aria-label="Filter columns" placeholder="Filter columns" value={columnQuery} onChange={(event) => setColumnQuery(event.target.value)} />
      </label></div>
      {view.tables.map((table) => {
        const columns = table.columns.filter((column) => [column.name, column.dtype, column.unit, column.sign_convention,
          column.tolerance_class, ...(column.measures ?? [])].join(" ").toLowerCase().includes(needle));
        return <details key={table.name} className="inset" open>
          <summary>{table.name} <span className="muted">· {number(table.rows)} rows</span></summary>
          {columns.length ? <Table label={`${table.name} columns`}>
            <thead><tr><th scope="col">Column</th><th scope="col">Type</th><th scope="col">Tolerance</th>
              <th scope="col">Unit</th><th scope="col">Sign</th><th scope="col">Measures</th></tr></thead>
            <tbody>{columns.map((column) => <tr key={column.name}><td><code>{column.name}</code></td>
              <td>{column.dtype}</td><td>{column.tolerance_class}</td><td>{column.unit ?? "—"}</td>
              <td>{column.sign_convention ?? "—"}</td><td className="wrap-cell">{column.measures?.length ? column.measures.map((measure) =>
                <a key={measure} className="text-link measure-link" href={href("measures", measure)}>{measure}</a>) : "—"}</td></tr>)}</tbody>
          </Table> : <p className="muted">{needle ? "No matching columns." : "No column metadata supplied."}</p>}
          <details><summary>Output SHA-256</summary><code>{table.sha256}</code></details>
        </details>;
      })}
      {showCsm && <>
        {bridge.isPending && <Waiting>Loading CSM roll-forward…</Waiting>}
        <ErrorMessage error={bridge.error} />
        {bridge.data && <div className="answer-chart"><WaterfallView data={bridge.data} title="CSM roll-forward" /></div>}
      </>}
    </>}
  </Panel>;
}

function CompareRuns({ runs }: { runs: Run[] }) {
  const { api, canSend } = useApi();
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  const [measure, setMeasure] = useState("");
  const [groupBy, setGroupBy] = useState("");
  const [selected, setSelected] = useState<Selection | null>(null);
  const runA = runs.find((run) => run.run_id === a);
  const runB = runs.find((run) => run.run_id === b);
  const product = runA?.products.length === 1 ? runA.products[0] : undefined;
  const measures = useApiQuery(["measures", product], (client) => client.measures(product), { enabled: Boolean(a && b) });
  const options = measures.data?.filter((entry) => entry.kind !== "bridge" &&
    (!entry.run_types || (runA && runB && entry.run_types.includes(runA.run_type) && entry.run_types.includes(runB.run_type)))) ?? [];
  const active = options.some(({ key }) => key === measure) ? measure : options[0]?.key ?? "";
  const comparison = useMutation({
    mutationFn: () => api.compare({ run_a: a, run_b: b, measures: [active],
      group_by: groupBy.split(",").map((value) => value.trim()).filter(Boolean) }),
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    if (canSend && a && b && active) comparison.mutate();
  }
  return <Panel className="padded stack">
    <div className="section-heading"><h2>Compare two runs</h2><ArrowLeftRight size={20} /></div>
    <form className="filters" onSubmit={submit}>
      {([["Run A", a, setA], ["Run B", b, setB]] as const).map(([label, value, update]) =>
        <Field key={label} label={label}><Select value={value} onChange={(event) => {
          update(event.target.value); comparison.reset();
        }}><option value="">Choose a run</option>
          {runs.map((run) => <option key={run.run_id} value={run.run_id}>{runLabel(run)} · {run.run_id}</option>)}</Select></Field>)}
      <Field label="Comparison measure"><Select value={active} disabled={!a || !b} onChange={(event) => {
        setMeasure(event.target.value); comparison.reset();
      }}><option value="">Choose a measure</option>
        {options.map((item) => <option key={item.key} value={item.key}>{measureName(item)}</option>)}</Select></Field>
      <Field label="Group by (optional)"><input className="input" placeholder="Product, Portfolio" value={groupBy} onChange={(event) => {
        setGroupBy(event.target.value); comparison.reset();
      }} /></Field>
      <Button tone="primary" type="submit" disabled={!canSend || !a || !b || !active || comparison.isPending}>Compare</Button>
    </form>
    <ErrorMessage error={comparison.error ?? measures.error} />
    {comparison.isPending && <Waiting>Comparing runs…</Waiting>}
    {comparison.data && <>
      <div className="line"><Chip tone={comparison.data.comparable ? "positive" : "warning"}>
        {comparison.data.comparable ? "Comparable" : "Comparability caveat"}</Chip>
        <span className="muted">Delta B − A</span></div>
      {!!comparison.data.comparability_notes?.length && <Notice>
        <ul className="caveat-list">{comparison.data.comparability_notes.map((note) => <li key={note}>{note}</li>)}</ul>
      </Notice>}
      {comparison.data.rows.length > 0 ? <Table label="Run comparison">
        <thead><tr><th scope="col">Measure</th><th scope="col" className="num">Run A</th><th scope="col" className="num">Run B</th>
          <th scope="col" className="num">Delta</th><th scope="col">Parity</th><th scope="col">Tolerance</th></tr></thead>
        <tbody>{comparison.data.rows.map((row, i) => <tr key={`${row.delta.evidence_id}-${i}`}>
          <td>{row.measure}{Object.values(row.keys ?? {}).length ? ` · ${Object.values(row.keys ?? {}).join(", ")}` : ""}</td>
          <td className="num"><Figure item={row.a} onSelect={setSelected} /></td>
          <td className="num"><Figure item={row.b} onSelect={setSelected} /></td>
          <td className="num"><Figure item={row.delta} onSelect={setSelected} /></td>
          <td><Status value={row.parity.verdict} /></td>
          <td><details><summary>{row.parity.tolerance_class}</summary><div>Allowed {row.parity.allowed}</div>
            <div>Maximum absolute difference {row.parity.max_abs_diff}</div></details></td>
        </tr>)}</tbody>
      </Table> : <Empty title="No comparison rows" />}
    </>}
    <EvidenceDrawer selected={selected} onClose={() => setSelected(null)} />
  </Panel>;
}

function AocRuns({ id }: { id?: string }) {
  const answers = useApiQuery(["answers"], (api) => api.answers());
  const [selected, setSelected] = useState("");
  const waterfalls = (answers.data ?? []).flatMap((answer) => {
    const waterfall = readWaterfall(answer.extra?.aoc_waterfall);
    return waterfall ? [{ answer, waterfall }] : [];
  });
  const current = waterfalls.find(({ answer }) => answer.answer_id === selected) ??
    waterfalls.find(({ waterfall }) => waterfall.run_id === id) ?? waterfalls[0];
  return <Panel className="padded stack">
    <h2>Analysis of change</h2>
    <ErrorMessage error={answers.error} />
    {answers.isPending && <Waiting />}
    {answers.isSuccess && !current && <Empty title="No recorded AoC waterfall">
      Released AoC answers with stored waterfall results appear here.
    </Empty>}
    {current && <>
      <Field label="Answer"><Select value={current.answer.answer_id} onChange={(event) => setSelected(event.target.value)}>
        {waterfalls.map(({ answer }) => <option key={answer.answer_id} value={answer.answer_id}>{answer.question}</option>)}
      </Select></Field>
      <WaterfallView data={current.waterfall} title="AoC waterfall" />
      <a className="text-link" href={href("ask", current.answer.thread_id)}>Open source thread</a>
    </>}
  </Panel>;
}

export function Runs({ id }: { id?: string }) {
  const [filters, setFilters] = useState<RunFilters>({});
  const [tab, setTab] = useState<"catalogue" | "compare" | "aoc">("catalogue");
  const runs = useApiQuery(["runs", filters], (api) => api.runs(filters), { enabled: tab === "catalogue" });
  const comparisonRuns = useApiQuery(["runs", {}], (api) => api.runs(), { enabled: tab === "compare" });
  const matrix = useApiQuery(["capabilities"], (api) => api.capabilities());
  const set = <K extends keyof RunFilters>(key: K, value: RunFilters[K]) =>
    setFilters((previous) => ({ ...previous, [key]: value || undefined }));
  const all = runs.data ?? [];
  return <div className="page">
    <PageTitle title="Runs catalogue">Inspect immutable run outputs, compare reporting measures, and review movement bridges.</PageTitle>
    <div className="tabs standalone-tabs" aria-label="Run views">
      <button type="button" aria-pressed={tab === "catalogue"} onClick={() => setTab("catalogue")}><Database size={16} />Catalogue</button>
      <button type="button" aria-pressed={tab === "compare"} onClick={() => setTab("compare")}><ArrowLeftRight size={16} />Compare runs</button>
      <button type="button" aria-pressed={tab === "aoc"} onClick={() => setTab("aoc")}>AoC waterfall</button>
    </div>
    {tab === "catalogue" && <>
      <Panel className="padded stack">
        <div className="filters">
          <Field label="Product"><Select value={filters.product ?? ""} onChange={(event) => set("product", event.target.value)}>
            <option value="">All products</option>{Object.keys(matrix.data?.products ?? {}).map((key) =>
              <option key={key} value={key}>{productName(key)}</option>)}
          </Select></Field>
          <Field label="Run type"><Select value={filters.run_type ?? ""} onChange={(event) => set("run_type", event.target.value as RunType)}>
            <option value="">All run types</option>{runTypes.map((value) => <option key={value}>{value}</option>)}
          </Select></Field>
          <Field label="Kind"><Select value={filters.kind ?? ""} onChange={(event) => set("kind", event.target.value as RunFilters["kind"])}>
            <option value="">All kinds</option><option value="engine_run">Engine run</option>
            <option value="saved_reference">Saved reference</option>
          </Select></Field>
          <Field label="From"><input type="date" className="input" value={filters.valuation_date_from ?? ""}
            onChange={(event) => set("valuation_date_from", event.target.value)} /></Field>
          <Field label="To"><input type="date" className="input" value={filters.valuation_date_to ?? ""}
            onChange={(event) => set("valuation_date_to", event.target.value)} /></Field>
          <Field label="Template"><input className="input" value={filters.template_id ?? ""} placeholder="Template ID"
            onChange={(event) => set("template_id", event.target.value)} /></Field>
        </div>
        <ErrorMessage error={runs.error ?? matrix.error} />
        {runs.isPending && <Waiting />}
        {all.length > 0 ? <Table label="Run catalogue">
          <thead><tr><th scope="col">Run</th><th scope="col">Product</th><th scope="col">Run type</th><th scope="col">Valuation date</th><th scope="col">Kind</th></tr></thead>
          <tbody>{all.map((run) => <tr key={run.run_id}>
            <td className="wrap-cell"><a className="text-link" href={href("runs", run.run_id)}>{runLabel(run)}</a>
              <code className="run-id">{run.run_id}</code></td>
            <td>{run.products.map(productName).join(", ")}</td><td>{run.run_type}</td>
            <td>{"valuation_date" in run ? run.valuation_date : "—"}</td>
            <td>{"kind" in run ? "Saved reference" : "Engine run"}</td>
          </tr>)}</tbody>
        </Table> : runs.isSuccess && <Empty title="No matching runs" />}
      </Panel>
      {id && <RunDetails key={id} id={id} run={all.find((run) => run.run_id === id)} />}
    </>}
    {tab === "compare" && <>
      <ErrorMessage error={comparisonRuns.error} />
      {comparisonRuns.isPending ? <Waiting /> : <CompareRuns runs={comparisonRuns.data ?? []} />}
    </>}
    {tab === "aoc" && <AocRuns id={id} />}
  </div>;
}

function MeasureDetail({ item }: { item: Measure }) {
  const [run, setRun] = useState("");
  const [caseName, setCase] = useState("Base");
  const [selected, setSelected] = useState<Selection | null>(null);
  const filter = item.product ? { product: item.product } : {};
  const runs = useApiQuery(["runs", filter], (api) => api.runs(filter));
  const compatible = (runs.data ?? []).filter((entry) => (!item.run_types || item.run_types.includes(entry.run_type)) &&
    (!item.products || item.products === "any" || entry.products.some((product) => item.products?.includes(product))));
  const options = compatible.find((entry) => entry.run_id === run)?.cases ?? [];
  const query = useApiQuery(["runMeasure", run, item.key, caseName], (api) => api.runMeasure(run, item.key, { case: caseName }),
    { enabled: Boolean(run) && item.kind !== "bridge" });
  return <Panel className="padded stack">
    <div><div className="overline">Measure detail</div><h2>{measureName(item)}</h2><code>{item.key}</code></div>
    <Details fields={[
      ["Unit", item.unit], ["Sign", item.sign], ["Basis", item.basis], ["Step", item.step],
      ["Table", item.table], ["Column", item.column], ["Documentation", item.doc],
    ]} />
    {item.description && <p>{item.description}</p>}
    {item.kind === "bridge" ? <p>Open an IFRS 17 run in the <a className="text-link" href={href("runs")}>runs catalogue</a> to view the CSM roll-forward.</p> :
      <div className="filters"><Field label="Run to inspect"><Select value={run} onChange={(event) => { setRun(event.target.value); setCase("Base"); }}>
        <option value="">Choose a run</option>{compatible.map((entry) => <option key={entry.run_id} value={entry.run_id}>{runLabel(entry)}</option>)}
      </Select></Field><Field label="Case"><Select value={caseName} disabled={!run} onChange={(event) => setCase(event.target.value)}>
        {[...new Set(["Base", ...options])].map((name) => <option key={name}>{name}</option>)}
      </Select></Field></div>}
    <ErrorMessage error={query.error ?? runs.error} />
    {query.isFetching && <Waiting>Loading measure…</Waiting>}
    {query.isSuccess && (query.data.length ? <ul className="measure-values">{query.data.map((entry) =>
      <li key={entry.evidence_id}><span>{entry.label}</span><Figure item={entry} onSelect={setSelected} /></li>)}</ul> : <Empty title="No measure values returned" />)}
    <EvidenceDrawer selected={selected} onClose={() => setSelected(null)} />
  </Panel>;
}

export function Measures({ id }: { id?: string }) {
  const [product, setProduct] = useState("");
  const [search, setSearch] = useState("");
  const measures = useApiQuery(["measures", product || undefined], (api) => api.measures(product || undefined));
  const matrix = useApiQuery(["capabilities"], (api) => api.capabilities());
  const visible = (measures.data ?? []).filter((item) => [item.key, item.label, item.column, item.description]
    .join(" ").toLowerCase().includes(search.trim().toLowerCase()));
  const selected = measures.data?.find((item) => item.key === id);
  return <div className="page">
    <PageTitle title="Measure browser">Find semantic measures by product, output column, unit and sign convention.</PageTitle>
    <Panel className="padded stack">
      <div className="filters">
        <Field label="Search measures"><input className="input" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Reserve, capital, CSM…" /></Field>
        <Field label="Product"><Select value={product} onChange={(event) => setProduct(event.target.value)}><option value="">All products</option>
          {Object.keys(matrix.data?.products ?? {}).map((key) => <option value={key} key={key}>{productName(key)}</option>)}
        </Select></Field>
      </div>
      <ErrorMessage error={measures.error ?? matrix.error} />
      {measures.isPending && <Waiting />}
      {visible.length > 0 ? <Table label="Measure catalogue">
        <thead><tr><th scope="col">Measure</th><th scope="col">Column</th><th scope="col">Unit</th><th scope="col">Sign</th><th scope="col">Step</th></tr></thead>
        <tbody>{visible.map((item, i) => <tr key={`${item.key}-${item.product ?? i}`}>
          <td className="wrap-cell"><a className="text-link" href={href("measures", item.key)}>{measureName(item)}</a>
            <code className="run-id">{item.key}</code></td>
          <td>{item.column ?? "—"}</td><td>{item.unit}</td><td>{item.sign}</td><td>{item.step ?? "—"}</td>
        </tr>)}</tbody>
      </Table> : measures.isSuccess && <Empty title="No matching measures" />}
    </Panel>
    {selected && <MeasureDetail key={selected.key} item={selected} />}
  </div>;
}
