import { useMutation } from "@tanstack/react-query";
import { Copy, FlaskConical } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { change, comparisonText } from "@/agents/lib/experiments";
import { titleCase } from "@/agents/lib/format";
import { filterTuning, tuningValue } from "@/agents/lib/tuning";
import { go } from "@/agents/places";
import { Agentic, useApi, useApiQuery } from "@/agents/provider";
import type { ExperimentDetail, ExperimentRequest, ExperimentTarget, PairwiseReport, TuningItem } from "@/agents/types";
import { area, Button, Chip, Empty, ErrorMessage, Field, input, PageHeader, Panel, Select, Status, Table, Waiting, Working } from "@/agents/ui";
import { Who } from "@/agents/Who";
import { statusOf } from "@/lib/status";
import { useOpen } from "@/shell/router";

/** What the agents are set to, and a trial of another value before anybody changes a file. */
export function TuningScreen() {
  const id = useOpen("experiment") ?? "";
  return <Agentic>
    <PageHeader title="Tuning" subtitle="What the agents are set to, where each setting is kept, and a way to try another value before you change it." actions={<Who />} />
    <Trial id={id} />
    <Settings />
  </Agentic>;
}

function CopyText({ text, name }: { text: string; name: string }) {
  const [said, setSaid] = useState("");
  return <span className="line">
    <Button size="sm" variant="ghost" icon={<Copy size={14} aria-hidden="true" />} aria-label={`Copy ${name}`}
      onClick={() => void Promise.resolve().then(() => navigator.clipboard.writeText(text)).then(() => setSaid("Copied"), () => setSaid("Select the text and copy it"))}>Copy</Button>
    <span role="status" className="muted">{said}</span>
  </span>;
}

export function Settings() {
  const inventory = useApiQuery(["tuning"], (api) => api.tuning());
  const [query, setQuery] = useState("");
  const groups = filterTuning(inventory.data?.groups ?? [], query);
  const searching = !!query.trim();
  return <Panel className="stack p-4">
    <div className="section-heading"><h2 className="type-subhead">All settings</h2>
      <input className={`${input} max-w-72`} type="search" aria-label="Find a setting" placeholder="Find a setting" value={query} onChange={(event) => setQuery(event.target.value)} /></div>
    <ErrorMessage error={inventory.error} retry={() => void inventory.refetch()} />
    {inventory.isPending && !inventory.error && <Waiting>Loading the settings</Waiting>}
    {inventory.isSuccess && !groups.length && <Empty title="No setting matches" action={<Button variant="primary" onClick={() => setQuery("")}>Show all settings</Button>}>Nothing in them has “{query.trim()}”.</Empty>}
    {groups.map((group) => <details key={`${group.name} ${searching}`} className="inset" open={searching}>
      <summary><span className="font-medium">{group.name}</span> <span className="muted">{group.items.length}</span></summary>
      <Table label={group.name}>
        <thead><tr><th scope="col">Setting</th><th scope="col">Value</th><th scope="col">Where to change it</th></tr></thead>
        <tbody>{group.items.map((item) => <Setting key={item.name} item={item} />)}</tbody>
      </Table>
    </details>)}
  </Panel>;
}

const Setting = ({ item }: { item: TuningItem }) => <tr className="*:align-top *:whitespace-normal">
  <th scope="row"><div>{item.name}</div><small>{item.affects}</small></th>
  <td className="break-all">{tuningValue(item.value)}</td>
  <td><code className="break-all">{item.source}</code><CopyText text={item.source} name={`the place of ${item.name}`} /></td>
</tr>;

const TARGETS: Record<ExperimentTarget, string> = {
  world: "An invented world, without the engine", workspace: "Your own runs",
  planted_books: "Books with one known change", asymmetry_books: "Books that react differently up and down",
};

export function Trial({ id }: { id: string }) {
  const { api, identity, canSend } = useApi();
  const catalog = useApiQuery(["experiments"], (client) => client.experiments());
  const [setting, setSetting] = useState("");
  const [value, setValue] = useState("");
  const [subset, setSubset] = useState<string[]>([]);
  const [name, setName] = useState("");
  const [targets, setTargets] = useState<ExperimentTarget[]>(["world"]);
  const start = useMutation({
    mutationFn: (body: ExperimentRequest) => api.startExperiment(body),
    onSuccess: (run) => { go("tuning", run.id); void catalog.refetch(); },
  });
  const detail = useApiQuery(["experiment", id], (client) => client.experiment(id), {
    enabled: !!id,
    refetchInterval: (query) => query.state.data?.summary.status === "running" ? 1000 : false,
  });
  const finished = detail.data && detail.data.summary.status !== "running";
  const listed = catalog.data?.experiments.find((run) => run.id === id)?.status;
  const refresh = catalog.refetch;
  // The list was read when the trial started, so it is read again once the trial ends.
  useEffect(() => { if (finished && listed === "running") void refresh(); }, [finished, listed, refresh]);
  const option = catalog.data?.settings.find((item) => item.setting === setting);
  const numeric = option?.kind === "number" || option?.kind === "integer";
  const ready = canSend && !!option && !!targets.length && (option.kind === "subset" ? !!subset.length : !!value.trim());

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!option || !ready || start.isPending) return;
    const filename = `${setting.slice("prompt.".length)}.md`;
    start.mutate({
      spec: { name: name.trim() || option.label, targets, overrides: [{
        setting, value: option.kind === "prompt" ? filename : option.kind === "subset" ? subset : numeric ? Number(value) : value.trim(),
      }] },
      prompt_files: option.kind === "prompt" ? [{ filename, text: value }] : [],
    });
  }

  return <Panel className="stack p-4">
    <h2 className="type-subhead">Try a change</h2>
    <p className="muted">The agents answer the test questions twice, as they are set now and with your value. Nothing is changed: you get the comparison, and the edit to make if you like it.</p>
    {identity.role !== "admin" ? <p>Only an administrator can start a trial. Change who you act as, at the top of the page.</p> : <form className="stack" onSubmit={submit}>
      <div className="grid gap-3 @3xl/main:grid-cols-2">
        <Field label="Setting"><Select value={setting} onChange={(event) => { setSetting(event.target.value); setValue(""); setSubset([]); start.reset(); }}>
          <option value="">Choose a setting</option>
          {catalog.data?.settings.map((item) => <option key={item.setting} value={item.setting}>{item.label}</option>)}</Select></Field>
        {option && option.kind !== "prompt" && option.kind !== "subset" && <Field label="New value"><input className={input} value={value} type={numeric ? "number" : "text"} maxLength={200}
          min={option.minimum ?? undefined} max={option.maximum ?? undefined} step={option.kind === "number" ? "any" : 1} onChange={(event) => setValue(event.target.value)} /></Field>}
        {option && <Field label="Name of the trial"><input className={input} maxLength={100} value={name} placeholder={option.label} onChange={(event) => setName(event.target.value)} /></Field>}
      </div>
      {option?.kind === "prompt" && <Field label="New instructions"><textarea className={area} rows={8} maxLength={65_536} value={value} onChange={(event) => setValue(event.target.value)} /></Field>}
      {option?.kind === "subset" && <Field label="Examples to use"><Select multiple value={subset} onChange={(event) => setSubset(Array.from(event.target.selectedOptions, (item) => item.value))}>
        {option.choices.map((item) => <option key={item}>{item}</option>)}</Select></Field>}
      <fieldset className="line"><legend className="type-caption mb-1 text-text-2">Try it on</legend>
        {catalog.data?.targets.map((target) => <label key={target} className="type-small mr-3 flex items-center gap-2"><input type="checkbox" checked={targets.includes(target)}
          onChange={(event) => setTargets(event.target.checked ? [...targets, target] : targets.filter((other) => other !== target))} />{TARGETS[target]}</label>)}
      </fieldset>
      <div><Button type="submit" variant="primary" icon={<FlaskConical size={15} aria-hidden="true" />} busy={start.isPending} disabled={!ready && !start.isPending}>Start the trial</Button></div>
      <ErrorMessage error={start.error} />
    </form>}
    <ErrorMessage error={catalog.error ?? detail.error} />
    {!!catalog.data?.experiments.length && <Field label="Trials so far"><Select value={id} onChange={(event) => go("tuning", event.target.value)}>
      <option value="">Choose a trial</option>
      {catalog.data.experiments.map((run) => <option key={run.id} value={run.id}>{run.name} · {statusOf(run.status).label}</option>)}</Select></Field>}
    {id && detail.isPending && !detail.error && <Waiting>Loading the trial</Waiting>}
    {detail.data && <TrialResult detail={detail.data} />}
  </Panel>;
}

export function TrialResult({ detail: { summary, pairwise, promotion } }: { detail: ExperimentDetail }) {
  if (summary.status === "running") return <Working>The agents are answering the test questions. This can take some minutes, and you can leave this page</Working>;
  if (summary.status === "failed") return <ErrorMessage error={summary.error || "The trial failed. The log of the service has the reason."} />;
  if (!pairwise) return <Empty title="No comparison was recorded" icon={FlaskConical}>Start the trial again to compare.</Empty>;
  return <div className="stack">
    <div className="section-heading"><h3 className="type-subhead">{summary.name}</h3><Status value={summary.status} /></div>
    <Comparison report={pairwise} />
    {promotion.length > 0 && <details className="inset"><summary>Make this change</summary><div className="stack">
      <p className="muted">Apply these lines to the file, then start the service again.</p>
      {promotion.map(({ file, diff }) => <div key={file} className="stack-small"><div className="section-heading"><code className="break-all">{file}</code><CopyText text={diff} name={`the change to ${file}`} /></div><pre className="data-block" tabIndex={0}>{diff}</pre></div>)}
    </div></details>}
  </div>;
}

const Verdict = ({ holds }: { holds: boolean }) => <Chip tone={holds ? "ok" : "bad"}>{holds ? "Not worse" : "Worse"}</Chip>;

function Comparison({ report }: { report: PairwiseReport }) {
  return <>
    <div className="line"><Verdict holds={report.no_regression} /><span className="muted">{report.no_regression ? "No measure got worse." : "At least one measure got worse."} The wording of the answers was not judged.</span></div>
    {report.inactive_settings.length > 0 && <p className="muted">Without effect on these tests: {report.inactive_settings.join(", ")}</p>}
    <Table label="Measures before and after">
      <thead><tr><th scope="col">Measure</th><th scope="col" className="num">Now</th><th scope="col" className="num">With your value</th><th scope="col" className="num">Must be</th><th scope="col">Result</th></tr></thead>
      <tbody>{report.metrics.map((row) => <tr key={row.name}>
        <th scope="row">{titleCase(row.name.replace(".", ", "))}</th>
        <td className="num">{comparisonText(row.baseline, row.unit)}</td>
        <td className="num">{comparisonText(row.variant, row.unit)}</td>
        <td className="num">{row.threshold === null ? "–" : `${row.rule} ${comparisonText(row.threshold, row.unit)}`}</td>
        <td>{row.no_regression === null ? "Not measured" : <Verdict holds={row.no_regression} />}</td>
      </tr>)}</tbody>
    </Table>
    <details><summary>Each test question</summary><div className="mt-3"><Table label="Each test question before and after">
      <thead><tr><th scope="col">Question</th><th scope="col">As expected</th><th scope="col">Checks</th><th scope="col" className="num">Time</th><th scope="col" className="num">Tokens</th></tr></thead>
      <tbody>{report.examples.map(({ id, target, baseline, variant }) => <tr key={`${target}/${id}`}>
        <th scope="row" className="whitespace-normal">{id}<small>{TARGETS[target]}</small></th>
        <td className="whitespace-normal">{baseline.expectation_met && !variant.expectation_met ? <Chip tone="bad">Yes → No</Chip> :
          change(baseline.expectation_met ? "Yes" : "No", variant.expectation_met ? "Yes" : "No")}
          {variant.problems.map((problem, i) => <p key={i}>{problem}</p>)}</td>
        <td>{change(...([baseline, variant].map(({ audit_verdict: verdict }) => verdict && statusOf(verdict).label) as [string | null, string | null]))}</td>
        <td className="num">{change(comparisonText(baseline.seconds, "seconds"), comparisonText(variant.seconds, "seconds"))}</td>
        <td className="num">{change(comparisonText(baseline.tokens, "tokens"), comparisonText(variant.tokens, "tokens"))}</td>
      </tr>)}</tbody>
    </Table></div></details>
  </>;
}
