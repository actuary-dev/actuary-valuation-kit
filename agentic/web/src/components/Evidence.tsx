import { useQueries } from "@tanstack/react-query";
import { ExternalLink, Fingerprint } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { useApi, useApiQuery } from "@/api/provider";
import type { AnswerRecord, Appendix, EvidenceItem, Passage } from "@/api/types";
import { currencyOf, unknownCurrency } from "@/lib/currency";
import { linkAnswer } from "@/lib/answer";
import { dateTime, formatValue, productName, titleCase, unitName } from "@/lib/format";
import { useMeasureNames } from "@/lib/measures";
import { basisName, columnLabel, fieldText, figureName, methodName, readable, shortRun, signName, toolName, variableHint } from "@/lib/names";
import { JsonExport } from "./JsonExport";
import { Chip, DataBlock, Details, Drawer, FieldBlock, ErrorMessage, Hint, Table, Waiting, preserveFocus } from "./ui";

export function EvidenceDrawer({ selected, onClose, actions }: {
  selected: { thread?: string; id: string; item?: EvidenceItem; column?: string | null } | null;
  onClose: () => void; actions?: (item: EvidenceItem) => ReactNode;
}) {
  const { api, identity, mode, canSend } = useApi();
  const evidence = useApiQuery(["evidence", selected?.thread, selected?.id], (client) =>
    client.evidence(selected!.thread!, selected!.id), { enabled: Boolean(selected?.thread) });
  const item = evidence.data?.item ?? selected?.item;
  const appendix = evidence.data?.appendix;
  const provenance = item?.provenance;
  const recipe = provenance?.query_sql ?? provenance?.function ?? appendix?.query_or_function ?? provenance?.tool ?? "";
  const measureNamed = useMeasureNames(Boolean(item?.measure));
  const runs = useQueries({
    queries: (provenance?.run_ids ?? []).map((id) => ({
      queryKey: [mode, identity.user, identity.role, "run", id],
      queryFn: () => api.run(id), enabled: canSend,
    })),
  });
  const refs = useQueries({
    queries: runs.map(({ data: run }, index) => {
      const product = run?.products.length === 1 ? run.products[0] : undefined;
      const filters = { product, run_type: run?.run_type, kind: "engine_run" as const, limit: 500,
        valuation_date_from: run?.valuation_date ?? undefined, valuation_date_to: run?.valuation_date ?? undefined };
      return {
        queryKey: [mode, identity.user, identity.role, "runs", filters, provenance?.run_ids[index]],
        queryFn: () => api.runs(filters),
        enabled: canSend && Boolean(run) && run?.kind !== "saved_reference",
      };
    }),
  });
  const columns = selected?.column ? [selected.column] : [...new Set(runs.flatMap(({ data: run }) =>
    run?.tables.flatMap((table) => table.columns.filter((entry) =>
      item?.measure && entry.measures?.includes(item.measure)).map((entry) => entry.name)) ?? []))];
  return <Drawer open={Boolean(selected)} onClose={onClose} title={item ? figureName(item.label) : "Evidence provenance"}
    description={selected?.id ?? "Evidence details"}>
    {evidence.isPending && !item && !evidence.error && selected && <Waiting>Loading evidence…</Waiting>}
    <ErrorMessage error={evidence.error} />
    {item && provenance && <>
      <div className="drawer-figure">{appendix?.formatted || formatValue(item)}</div>
      {actions?.(item)}
      <Details fields={[
        ["Measure", item.measure && <span title={variableHint(item.measure)}>{measureNamed(item.measure)}</span>],
        ["Column", columns.length ? <span title={columns.map(variableHint).join("\n")}>{columns.map(columnLabel).join(", ")}</span> : null], ["Basis", basisName(item.basis ?? "none")],
        ["Step", item.step], ["Unit", unitName(item.unit, currencyOf(runs.map(({ data }) => data), [item]) ?? unknownCurrency)], ["Sign", item.sign_convention && signName(item.sign_convention)],
        ["Filters", Object.keys(item.filters ?? {}).length ? Object.entries(item.filters ?? {}).map(([name, value]) => <div key={name} title={variableHint(name)}>{readable(name)}: {typeof value === "string" ? fieldText(name, value) : String(value)}</div>) : null],
        ["Value storage", item.shape === "vector" ? <DataBlock value={item.vector} /> : item.table_ref],
      ]} />
      <h3>Runs and inputs</h3>
      {provenance.run_ids.map((id, index) => {
        const ref = refs[index]?.data?.find((entry) => entry.run_id === id);
        const engine = ref && "engine_build" in ref ? ref : undefined;
        const run = runs[index]?.data;
        return <div className="inset stack" key={id}>
          <code>{id}</code>
          <Details fields={[
            ["Template", engine?.template_id ?? (typeof run?.settings?.template_id === "string" ? run.settings.template_id : null)],
            ["Valuation date", (run?.valuation_date ?? engine?.valuation_date) && dateTime((run?.valuation_date ?? engine?.valuation_date)!)],
            ["Assumption set", engine?.assumption_set_id ?? (typeof run?.settings?.assumption_set_id === "string" ? run.settings.assumption_set_id : null)],
            ["Engine version", engine?.engine_version],
            ["Engine build", engine?.engine_build ?? (typeof run?.settings?.engine_build === "string" ? run.settings.engine_build : null)],
            ["Kernel identities", engine && Object.keys(engine.kernel_identities).length ?
              Object.entries(engine.kernel_identities).map(([product, digest]) => <div key={product}>{productName(product)}: <code>{String(digest)}</code></div>) : null],
            ["Specification SHA-256", engine?.spec_sha256], ["Configuration SHA-256", engine?.config_sha256],
          ]} />
          {engine?.inputs.length ? <details><summary>Input digests</summary>
            <FieldBlock value={engine.inputs} /></details> : null}
          <ErrorMessage error={runs[index]?.error} />
          <ErrorMessage error={refs[index]?.error} />
        </div>;
      })}
      {appendix && [appendix.templates, appendix.valuation_dates, appendix.assumption_sets,
        appendix.engine_versions, appendix.kernel_identities].some((values) => values?.length) &&
        <details className="inset">
          <summary>Recorded appendix metadata</summary>
          <Details fields={[
            ["Templates", appendix.templates?.join(", ")], ["Valuation dates", appendix.valuation_dates?.map(dateTime).join(", ")],
            ["Assumption sets", appendix.assumption_sets?.join(", ")], ["Engine versions", appendix.engine_versions?.join(", ")],
            ["Kernel identities", appendix.kernel_identities?.join(", ")],
          ]} />
        </details>}
      <h3>How it was made</h3>
      <p>{methodName(recipe)}</p>
      <DataBlock value={recipe} />
      <Details fields={[
        ["Tool", <span key="tool" title={provenance.tool}>{toolName(provenance.tool)}</span>], ["Function version", provenance.function_version],
        ["Computed", dateTime(provenance.computed_at)], ["Made from", provenance.parents?.join(", ")],
        ["Query SHA-256", provenance.query_sha256], ["Arguments SHA-256", provenance.arguments_sha256],
        ["Result SHA-256", provenance.result_sha256],
      ]} />
      {provenance.arguments && <><h3>Arguments</h3><FieldBlock value={provenance.arguments} /></>}
      <h3>Output file digests</h3>
      <FieldBlock value={provenance.source_files} />
      <JsonExport key={item.evidence_id} filename={`${item.evidence_id}.json`} label="evidence JSON" value={() => evidence.data ?? { item }} />
    </>}
  </Drawer>;
}

export function PassageBody({ passage }: { passage: Passage }) {
  return <>
    <div className="line"><Chip>{titleCase(passage.doc_type)}</Chip>{passage.product && <Chip>{productName(passage.product)}</Chip>}</div>
    <Details fields={[["Document", passage.path], ["Section", passage.anchor], ["Revision", passage.commit]]} />
    <blockquote className="passage">{passage.text}</blockquote>
  </>;
}

function CitationDrawer({ source, onClose }: { source: string | null; onClose: () => void }) {
  const query = useApiQuery(["citation", source], async (api) => {
    const anchor = source!.split("#").at(-1)?.split("@")[0] ?? source!;
    const passages = await api.search({ q: anchor.replaceAll("-", " "),
      scope: ["engine", "product", "regulation", "governance", "design_log"] });
    return passages.find((item) => `${item.path}#${item.anchor}${item.commit ? `@${item.commit}` : ""}` === source) ?? null;
  }, { enabled: Boolean(source) });
  return <Drawer title={query.data?.heading ?? "Citation"} description={source ?? "Methodology passage"}
    open={Boolean(source)} onClose={onClose}>
    {query.isFetching && <Waiting>Finding the cited passage…</Waiting>}
    <ErrorMessage error={query.error} />
    {query.data && <PassageBody passage={query.data} />}
    {query.data === null && <p>The passage at this exact revision is unavailable in the methodology search results.</p>}
  </Drawer>;
}

const noEvidence: EvidenceItem[] = [];

function AnswerEvidenceChip({ row, thread, item, onSelect, children, active }: {
  row: Appendix; thread: string; item?: EvidenceItem; onSelect: (item?: EvidenceItem) => void;
  children: ReactNode; active?: boolean;
}) {
  const [hovered, setHovered] = useState(false);
  const evidence = useApiQuery(["evidence", thread, row.evidence_id],
    (api) => api.evidence(thread, row.evidence_id), { enabled: hovered && !item });
  const result = item ?? evidence.data?.item;
  const tip = <><strong>{figureName(row.label)}</strong><br />{row.run_ids.length === 1 ? "Run" : "Runs"} {row.run_ids.map(shortRun).join(", ")}
    {result && <><br />{basisName(result.basis ?? "none")}{result.step != null && ` · step ${result.step}`}{result.measure && <><br />{variableHint(result.measure)}</>}</>}</>;
  return <Hint text={tip} onOpenChange={setHovered}><button type="button" className="evidence-chip"
    data-figure-active={active || undefined} onClick={(event) => {
    preserveFocus(event.currentTarget);
    onSelect(result);
  }} aria-label={`${figureName(row.label)}, ${String(children)}, open evidence`}>{children}<Fingerprint size={13} /></button></Hint>;
}

export function AnswerText({ record, evidence = noEvidence, onEvidence, activeEvidence }: {
  record: AnswerRecord; evidence?: EvidenceItem[];
  onEvidence?: (id: string, item?: EvidenceItem) => void;
  activeEvidence?: (id: string, item?: EvidenceItem) => boolean;
}) {
  const [selected, setSelected] = useState<{ thread: string; id: string; item?: EvidenceItem } | null>(null);
  const [citation, setCitation] = useState<string | null>(null);
  const { markdown } = linkAnswer(record);
  const components = useMemo<Components>(() => {
    const index = new Map(evidence.map((item) => [item.evidence_id, item]));
    return {
        a({ href, children }) {
          const id = href?.match(/^#evidence-(ev_[0-9a-f]{12})$/)?.[1];
          const row = record.appendix.find((entry) => entry.evidence_id === id);
          if (id && row) return <AnswerEvidenceChip row={row} thread={record.thread_id} item={index.get(id)}
            active={activeEvidence?.(id, index.get(id))}
            onSelect={(item) => onEvidence ? onEvidence(id, item) :
              setSelected({ id, item, thread: record.thread_id })}>{children}</AnswerEvidenceChip>;
          const marker = href?.match(/^#citation-(\d+)$/)?.[1];
          const source = marker ? record.citations[Number(marker) - 1] : undefined;
          if (source) return <Hint text={source}><button type="button" className="citation-link"
            aria-label={`Open citation ${marker}`} onClick={(event) => {
              preserveFocus(event.currentTarget);
              setCitation(source);
            }}>{children}</button></Hint>;
          return <>{children}</>;
        },
        img() { return null; },
        table({ children }) { return <Table label="Answer table">{children}</Table>; },
    };
  }, [record, evidence, onEvidence, activeEvidence]);

  return <>
    <div className="answer-markdown">
      <Markdown skipHtml remarkPlugins={[remarkGfm]} components={components}>{markdown}</Markdown>
    </div>
    {record.citations.length > 0 && <div className="answer-sources">
      <div className="overline">Sources</div>
      {record.citations.map((source, i) => <button type="button" className="source-button" key={source} onClick={(event) => {
        preserveFocus(event.currentTarget);
        setCitation(source);
      }}><span className="mono">[{i + 1}]</span><span>{source.split("#")[0]}</span><ExternalLink size={13} /></button>)}
    </div>}
    <EvidenceDrawer selected={selected} onClose={() => setSelected(null)} />
    <CitationDrawer source={citation} onClose={() => setCitation(null)} />
  </>;
}
