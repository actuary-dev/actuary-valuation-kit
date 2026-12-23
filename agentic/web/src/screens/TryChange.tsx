import { useMutation } from "@tanstack/react-query";
import { FlaskConical } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useApi, useApiQuery } from "@/api/provider";
import type {
  ExperimentDetail, ExperimentRequest, ExperimentTarget, PairwiseReport, Promotion,
} from "@/api/types";
import {
  Button, Chip, Empty, ErrorMessage, Field, Panel, Select, Status, Table, Waiting, Working,
} from "@/components/ui";
import { statusMeta } from "@/lib/status";
import { change, comparisonText } from "@/lib/experiments";

function Comparison({ report }: { report: PairwiseReport }) {
  return <>
    <p><Chip tone={report.no_regression ? "positive" : "negative"}>
      {report.no_regression ? "No regression" : "Regression detected"}
    </Chip></p>
    <Table label="Metric comparison">
      <thead><tr><th>Metric</th><th className="num">Baseline</th><th className="num">Variant</th><th className="num">Threshold</th><th>Verdict</th></tr></thead>
      <tbody>{report.metrics.map((row) => <tr key={row.name}>
        <th scope="row">{row.name.replaceAll("_", " ").replace(".", " · ")}</th>
        <td className="num">{comparisonText(row.baseline, row.unit)}</td>
        <td className="num">{comparisonText(row.variant, row.unit)}</td>
        <td className="num">{row.threshold === null ? "–" : `${row.rule} ${comparisonText(row.threshold, row.unit)}`}</td>
        <td>{row.no_regression === null ? "Not measured" :
          <Chip tone={row.no_regression ? "positive" : "negative"}>
            {row.no_regression ? "No regression" : "Regression"}
          </Chip>}</td>
      </tr>)}</tbody>
    </Table>
    <p>Narrative quality · {report.narrative_quality}</p>
    {report.inactive_settings.length > 0 && <p>
      Settings inactive for these targets · {report.inactive_settings.join(", ")}
    </p>}
    <details>
      <summary>Example comparison</summary>
      <Table label="Example comparison">
        <thead><tr><th>Example</th><th>Expectation</th><th>Audit</th><th className="num">Latency</th><th className="num">Tokens</th></tr></thead>
        <tbody>{report.examples.map(({ id, target, baseline, variant }) => <tr key={`${target}/${id}`}>
          <th scope="row">{id}<span className="run-id">{target}</span></th>
          <td>
            {!variant.expectation_met && baseline.expectation_met
              ? <Chip tone="negative">Pass → Fail</Chip>
              : change(baseline.expectation_met ? "Pass" : "Fail", variant.expectation_met ? "Pass" : "Fail")}
            {variant.problems.map((problem, index) => <p key={index}>{problem}</p>)}
          </td>
          <td>{change(baseline.audit_verdict, variant.audit_verdict)}</td>
          <td className="num">{change(comparisonText(baseline.seconds, "seconds"), comparisonText(variant.seconds, "seconds"))}</td>
          <td className="num">{change(comparisonText(baseline.tokens, "tokens"), comparisonText(variant.tokens, "tokens"))}</td>
        </tr>)}</tbody>
      </Table>
    </details>
  </>;
}

function CopyDiff({ promotion }: { promotion: Promotion }) {
  const diff = useRef<HTMLTextAreaElement>(null);
  const [message, setMessage] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(promotion.diff);
      setMessage("Diff copied.");
    } catch {
      diff.current?.focus();
      diff.current?.select();
      setMessage("The diff is selected. Use your copy shortcut.");
    }
  }
  return <div className="stack">
    <Field label={promotion.file}>
      <textarea className="input mono" readOnly ref={diff} value={promotion.diff} rows={6} />
    </Field>
    <div><Button onClick={() => void copy()}>Copy diff</Button> <span role="status">{message}</span></div>
  </div>;
}

export function ExperimentResult({ detail }: { detail: ExperimentDetail }) {
  const [promote, setPromote] = useState(false);
  if (detail.summary.status === "running") return <Working>Evaluation running…</Working>;
  if (detail.summary.status === "failed") return <ErrorMessage
    error={detail.summary.error || "The experiment failed. The service log has the reason."} />;
  if (!detail.pairwise) return <Empty title="No comparison was recorded" icon={FlaskConical}>Start the experiment again to compare it.</Empty>;
  return <div className="stack">
    <div className="section-heading"><h3>{detail.summary.name}</h3><Status value={detail.summary.status} /></div>
    <Comparison report={detail.pairwise} />
    {detail.promotion.length > 0 && <>
      <div><Button aria-expanded={promote} onClick={() => setPromote(!promote)}>Promote</Button></div>
      {promote && detail.promotion.map((item) => <CopyDiff key={item.file} promotion={item} />)}
    </>}
  </div>;
}

export function TryChange() {
  const { api, mode, identity, canSend } = useApi();
  const live = mode === "live";
  const catalog = useApiQuery(["experiments"], (client) => client.experiments(), { enabled: live });
  const [id, setId] = useState("");
  const [setting, setSetting] = useState("");
  const [value, setValue] = useState("");
  const [name, setName] = useState("");
  const [subset, setSubset] = useState<string[]>([]);
  const [targets, setTargets] = useState<ExperimentTarget[]>(["world"]);
  const start = useMutation({
    mutationFn: (body: ExperimentRequest) => api.startExperiment(body),
    onSuccess: (run) => { setId(run.id); void catalog.refetch(); },
  });
  const detail = useApiQuery(["experiment", id], (client) => client.experiment(id), {
    enabled: live && Boolean(id),
    refetchInterval: (query) => query.state.data?.summary.status === "running" ? 700 : false,
  });
  const finished = detail.data && detail.data.summary.status !== "running";
  const listed = catalog.data?.experiments.find((run) => run.id === id)?.status;
  const refresh = catalog.refetch;
  // The list was read when the experiment started, so read it again once the experiment ends.
  useEffect(() => { if (finished && listed === "running") void refresh(); }, [finished, listed, refresh]);
  const options = catalog.data?.settings ?? [];
  const option = options.find((item) => item.setting === setting);
  const numeric = option?.kind === "number" || option?.kind === "integer";
  const ready = Boolean(option && targets.length && (option.kind === "subset" ? subset.length : value.trim()));

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSend || !option || !ready || start.isPending) return;
    const filename = `${setting.slice("prompt.".length)}.md`;
    start.mutate({
      spec: { name: name.trim() || option.label, targets, overrides: [{
        setting, value: option.kind === "prompt" ? filename
          : option.kind === "subset" ? subset : numeric ? Number(value) : value.trim(),
      }] },
      prompt_files: option.kind === "prompt" ? [{ filename, text: value }] : [],
    });
  }

  return <Panel className="stack padded try-change">
    <h2>Try a change</h2>
    {!live && <p>Connect to the live service to run tuning experiments.</p>}
    {live && identity.role !== "admin" && <p>An admin can start a tuning experiment.</p>}
    {live && identity.role === "admin" && <form className="stack" onSubmit={submit}>
      <div className="try-change-fields">
        <Field label="Tunable setting">
          <Select value={setting} onChange={(event) => {
            setSetting(event.target.value); setValue(""); setSubset([]); start.reset();
          }}>
            <option value="">Select a setting</option>
            {options.map((item) => <option key={item.setting} value={item.setting}>{item.label}</option>)}
          </Select>
        </Field>
        <Field label="Experiment name"><input className="input" maxLength={100} value={name}
          placeholder={option?.label} onChange={(event) => setName(event.target.value)} /></Field>
      </div>
      {option?.kind === "prompt" && <Field label="Alternative prompt">
        <textarea className="input mono" rows={6} maxLength={65_536} value={value}
          onChange={(event) => setValue(event.target.value)} />
      </Field>}
      {option?.kind === "subset" && <Field label="Examples">
        <Select multiple value={subset} onChange={(event) =>
          setSubset(Array.from(event.target.selectedOptions, (item) => item.value))}>
          {option.choices.map((item) => <option key={item}>{item}</option>)}
        </Select>
      </Field>}
      {option && option.kind !== "prompt" && option.kind !== "subset" && <Field label="New value">
        <input className="input" value={value} type={numeric ? "number" : "text"}
          min={option.minimum ?? undefined} max={option.maximum ?? undefined}
          maxLength={200} step={option.kind === "number" ? "any" : 1}
          onChange={(event) => setValue(event.target.value)} />
      </Field>}
      <fieldset className="try-change-targets">
        <legend>Evaluation targets</legend>
        {catalog.data?.targets.map((target) => <label key={target}>
          <input type="checkbox" checked={targets.includes(target)} onChange={(event) => {
            setTargets(event.target.checked ? [...targets, target] : targets.filter((value) => value !== target));
          }} /> {target === "world" ? "World (offline)" : target}
        </label>)}
      </fieldset>
      <div><Button type="submit" tone="primary" disabled={!canSend || !ready || start.isPending}>Start experiment</Button></div>
      {start.isPending && <Working>Starting the experiment…</Working>}
      <ErrorMessage error={start.error} />
    </form>}
    <ErrorMessage error={catalog.error ?? detail.error} />
    {Boolean(catalog.data?.experiments.length) && <Field label="Experiments">
      <Select value={id} onChange={(event) => setId(event.target.value)}>
        <option value="">Select an experiment</option>
        {catalog.data?.experiments.map((run) =>
          <option key={run.id} value={run.id}>{run.name} · {statusMeta(run.status).label.toLowerCase()}</option>)}
      </Select>
    </Field>}
    {id && detail.isPending && !detail.error && <Waiting>Loading experiment…</Waiting>}
    {detail.data && <ExperimentResult key={detail.data.summary.id} detail={detail.data} />}
  </Panel>;
}
