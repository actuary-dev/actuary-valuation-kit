import { Activity, ArrowUpRight, BookOpen, Check, RefreshCw, Search } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useApi, useApiQuery } from "@/api/provider";
import type { DocsSearch } from "@/api/client";
import type { JobView, Passage, Scope } from "@/api/types";
import { PassageBody } from "@/components/Evidence";
import { RunRefs } from "@/components/Selection";
import {
  Button, Chip, Details, Drawer, Empty, ErrorMessage, Field, PageTitle, Panel, Select, Status, Table, Waiting,
  preserveFocus,
} from "@/components/ui";
import { number, productName, titleCase } from "@/lib/format";
import { basisName, runTypeName, toolName } from "@/lib/names";
import { jobEnded, jobStage } from "@/lib/status";

/** Look often while a job can still change, and rarely when only a new job could appear. */
export const jobPollMs = (jobs: JobView[] = []) => jobs.some(({ state }) => !jobEnded(state)) ? 4000 : 30_000;

export function Jobs() {
  const { canSend } = useApi();
  const jobs = useApiQuery(["jobs"], (api) => api.jobs(), { refetchInterval: (query) => jobPollMs(query.state.data) });
  return <div className="page">
    <PageTitle title="Jobs monitor">Follow each engine job and open the runs it produced.</PageTitle>
    <Panel className="padded stack">
      <div className="section-heading"><h2>Engine jobs</h2><Button onClick={() => void jobs.refetch()} disabled={!canSend || jobs.isFetching}>
        <RefreshCw size={15} aria-hidden="true" className={jobs.isFetching ? "busy" : undefined} />Refresh
      </Button></div>
      <ErrorMessage error={jobs.error} />
      {jobs.isPending && !jobs.error && <Waiting>Loading jobs…</Waiting>}
      {jobs.data?.length ? <Table label="Jobs">
        <thead><tr><th scope="col">Job</th><th scope="col">State</th><th scope="col" className="num">Elapsed</th>
          <th scope="col" className="num">Estimate</th><th scope="col">Runs produced</th></tr></thead>
        <tbody>{jobs.data.map((job) => {
          const stage = jobStage(job);
          return <tr key={job.job_id}>
            <td><code>{job.job_id}</code>{job.task_id && <span className="run-id">Task {job.task_id}</span>}</td>
            <td className="wrap-cell"><Status value={job.state} />
              {stage && stage !== job.error && <span className="run-id">{titleCase(stage)}</span>}
              {job.error && <span className="cell-error">{titleCase(job.error)}</span>}</td>
            <td className="num">{seconds(job.elapsed_seconds)}</td><td className="num">{seconds(job.estimate_seconds)}</td>
            <td className="wrap-cell"><RunRefs ids={job.run_ids} /></td>
          </tr>;
        })}</tbody>
      </Table> : jobs.isSuccess && <Empty title="No jobs recorded" icon={Activity}>Jobs appear here when an approved task needs the engine.</Empty>}
    </Panel>
  </div>;
}
const seconds = (value?: number | null) => value ? `${number(value, 1)} s` : "–";

const scopes: Scope[] = ["engine", "product", "regulation", "governance", "design_log"];
export function Methodology() {
  const [q, setQuery] = useState("");
  const [scope, setScope] = useState<Scope | "">("");
  const [product, setProduct] = useState("");
  const [request, setRequest] = useState<DocsSearch>();
  const [passage, setPassage] = useState<Passage | null>(null);
  const matrix = useApiQuery(["capabilities"], (api) => api.capabilities());
  const results = useApiQuery(["docs", request], (api) => api.search(request!), { enabled: Boolean(request) });

  function search(event: FormEvent) {
    event.preventDefault();
    if (q.trim()) setRequest({ q: q.trim(), scope: scope ? [scope] : scopes, product: product || undefined });
  }
  return <div className="page">
    <PageTitle title="Methodology search">Look up engine, product, regulatory and governance passages.</PageTitle>
    <Panel className="padded stack">
      <form className="filters" onSubmit={search}>
        <Field label="Search methodology"><input className="input" value={q} onChange={(event) => setQuery(event.target.value)}
          placeholder="Reserve components, measurement perimeter…" required /></Field>
        <Field label="Scope"><Select value={scope} onChange={(event) => setScope(event.target.value as Scope | "")}>
          <option value="">All scopes</option>{scopes.map((entry) => <option key={entry} value={entry}>{titleCase(entry)}</option>)}
        </Select></Field>
        <Field label="Product"><Select value={product} onChange={(event) => setProduct(event.target.value)}>
          <option value="">All products</option>{Object.keys(matrix.data?.products ?? {}).map((entry) =>
            <option key={entry} value={entry}>{productName(entry)}</option>)}
        </Select></Field>
        <Button tone="primary" type="submit" disabled={!q.trim()}><Search size={16} />Search</Button>
      </form>
      <ErrorMessage error={results.error ?? matrix.error} />
      {results.isFetching && <Waiting>Searching methodology…</Waiting>}
      {results.data?.length ? <ul className="result-list">{results.data.map((item) => <li key={item.passage_id}>
        <Button tone="ghost" className="result-link" onClick={(event) => { preserveFocus(event.currentTarget); setPassage(item); }}>
          <BookOpen size={17} /><span>{item.heading}</span><ArrowUpRight size={15} />
        </Button>
        <div className="line"><Chip>{titleCase(item.doc_type)}</Chip><code>{item.path}</code></div>
        <p>{item.text.length > 240 ? `${item.text.slice(0, 240).trimEnd()}…` : item.text}</p>
      </li>)}</ul> : results.isSuccess && <Empty title="No matching passages" icon={BookOpen}>Try fewer words, or search every scope.</Empty>}
      {!request && <Empty title="Search the methodology library" icon={BookOpen}>
        Results link to the exact passage and revision an answer can cite.</Empty>}
    </Panel>
    <Drawer title={passage?.heading ?? "Passage"} description={passage?.passage_id ?? "Methodology"}
      open={Boolean(passage)} onClose={() => setPassage(null)}>{passage && <PassageBody passage={passage} />}</Drawer>
  </div>;
}

export function Capabilities() {
  const query = useApiQuery(["capabilities"], (api) => api.capabilities());
  const products = Object.entries(query.data?.products ?? {});
  return <div className="page">
    <PageTitle title="Capability matrix">Review supported run types, model bases, shocks and reporting steps by product.</PageTitle>
    <Panel className="padded stack">
      <ErrorMessage error={query.error} />{query.isPending && !query.error && <Waiting>Loading products…</Waiting>}
      {products.length > 0 && <Table label="Product capabilities">
        <thead><tr><th scope="col">Product</th><th scope="col">Run types</th><th scope="col">Built-in cases</th>
          <th scope="col">Bases</th><th scope="col">IFRS 17</th><th scope="col">Steps (months)</th><th scope="col">Shocks and metrics</th></tr></thead>
        <tbody>{products.map(([product, capability]) => <tr key={product}>
          <th scope="row">{productName(product)}</th><td className="wrap-cell">{capability.run_types.map(runTypeName).join(", ")}</td>
          <td>{capability.native_cases ? <span className="line positive"><Check size={14} />Yes</span> : "No"}</td>
          <td>{capability.bases.map(basisName).join(", ")}</td><td>{capability.ifrs17_model ?? "–"}</td>
          <td>Per policy {capability.seriatim_step}<br />Capital {capability.capital_step ?? "–"}</td>
          <td><details><summary>View</summary><div className="wrap-cell">{capability.supported_shocks.map(titleCase).join(", ") || "No shocks"}</div>
            <div className="wrap-cell muted">{capability.case_impact_metrics.map(titleCase).join(", ") || "No case-impact metrics"}</div></details></td>
        </tr>)}</tbody>
      </Table>}
    </Panel>
  </div>;
}

export function About() {
  const { mode } = useApi();
  const service = useApiQuery(["info"], (api) => api.info());
  return <div className="page">
    <PageTitle title="About Agent Console">Service, engine and tool server information.</PageTitle>
    <Panel className="padded stack">
      <ErrorMessage error={service.error} />{service.isPending && !service.error && <Waiting>Loading service details…</Waiting>}
      {service.data && <>
        <div className="section-heading"><h2>Actuary Valuation Kit</h2><Chip tone={mode === "demo" ? "warning" : "positive"}>
          {mode === "demo" ? "Sample data" : "Live service"}</Chip></div>
        <Details fields={[
          ["Service version", service.data.version], ["Engine version", service.data.engine_version],
          ["Engine build", service.data.engine_build], ["Model provider", titleCase(service.data.model_provider)],
          ["Catalogue runs", number(service.data.runs)],
          ["Current user", typeof service.data.user?.user_id === "string" ? service.data.user.user_id : null],
          ["Role", typeof service.data.user?.role === "string" ? titleCase(service.data.user.role) : null],
        ]} />
        <h3>Tool servers</h3>
        <div className="about-grid">{service.data.servers.map((server) => <article key={server.name} className="inset stack-small">
          <h4>{toolName(server.name)}</h4><div className="line"><code>{server.name}</code><Chip>{server.version}</Chip><Chip>{titleCase(server.transport)}</Chip></div>
          <ul className="tool-list">{server.tools.map((tool) => <li key={tool}><span>{toolName(tool)}</span><code>{tool}</code></li>)}</ul>
        </article>)}</div>
      </>}
    </Panel>
  </div>;
}
