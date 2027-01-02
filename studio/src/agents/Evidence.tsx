import { useQueries } from "@tanstack/react-query";
import { Fingerprint } from "lucide-react";
import { useState, type ReactNode } from "react";
import { agentKey, useApi, useApiQuery } from "@/agents/provider";
import type { AnswerRecord, Appendix, EvidenceItem, Passage } from "@/agents/types";
import { currencyOf, unknownCurrency } from "@/agents/lib/currency";
import { linkAnswer } from "@/agents/lib/answer";
import { dateTime, formatValue, productName, titleCase, unitName } from "@/agents/lib/format";
import { useMeasureNames } from "@/agents/lib/measures";
import { basisName, columnLabel, fieldText, figureName, methodName, readable, shortRun, signName, toolName, variableHint } from "@/agents/lib/names";
import { Chip, DataBlock, Details, Drawer, ErrorMessage, FieldBlock, Hint, JsonExport, link, Waiting } from "@/agents/ui";
import { Prose } from "@/components/Prose";

export function EvidenceDrawer({ selected, onClose, actions }: {
  selected: { thread?: string; id: string; item?: EvidenceItem; column?: string | null } | null;
  onClose: () => void; actions?: (item: EvidenceItem) => ReactNode;
}) {
  const held = useApi();
  const { api, canSend } = held;
  const evidence = useApiQuery(["evidence", selected?.thread, selected?.id], (client) =>
    client.evidence(selected!.thread!, selected!.id), { enabled: Boolean(selected?.thread) });
  const item = evidence.data?.item ?? selected?.item;
  const appendix = evidence.data?.appendix;
  const provenance = item?.provenance;
  const recipe = provenance?.query_sql ?? provenance?.function ?? appendix?.query_or_function ?? provenance?.tool ?? "";
  const measureNamed = useMeasureNames(Boolean(item?.measure));
  const runs = useQueries({
    queries: (provenance?.run_ids ?? []).map((id) => ({
      queryKey: agentKey(held, "run", id),
      queryFn: () => api.run(id), enabled: canSend,
    })),
  });
  const refs = useQueries({
    queries: runs.map(({ data: run }, index) => {
      const product = run?.products.length === 1 ? run.products[0] : undefined;
      const filters = { product, run_type: run?.run_type, kind: "engine_run" as const, limit: 500,
        valuation_date_from: run?.valuation_date ?? undefined, valuation_date_to: run?.valuation_date ?? undefined };
      return {
        queryKey: agentKey(held, "runs", filters, provenance?.run_ids[index]),
        queryFn: () => api.runs(filters),
        enabled: canSend && Boolean(run) && run?.kind !== "saved_reference",
      };
    }),
  });
  const columns = selected?.column ? [selected.column] : [...new Set(runs.flatMap(({ data: run }) =>
    run?.tables.flatMap((table) => table.columns.filter((entry) =>
      item?.measure && entry.measures?.includes(item.measure)).map((entry) => entry.name)) ?? []))];
  return <Drawer open={Boolean(selected)} onClose={onClose} title={item ? figureName(item.label) : "Where this figure comes from"}
    description={selected?.id ?? ""}>
    {evidence.isPending && !item && !evidence.error && selected && <Waiting>Loading evidence</Waiting>}
    <ErrorMessage error={evidence.error} />
    {item && provenance && <>
      <div className="type-figure text-[30px] leading-9 text-accent-text">{appendix?.formatted || formatValue(item)}</div>
      {actions?.(item)}
      <Details fields={[
        ["Measure", item.measure && <span title={variableHint(item.measure)}>{measureNamed(item.measure)}</span>],
        ["Column", columns.length ? <span title={columns.map(variableHint).join("\n")}>{columns.map(columnLabel).join(", ")}</span> : null], ["Basis", basisName(item.basis ?? "none")],
        ["Step", item.step], ["Unit", unitName(item.unit, currencyOf(runs.map(({ data }) => data), [item]) ?? unknownCurrency)], ["Sign", item.sign_convention && signName(item.sign_convention)],
        ["Filters", Object.keys(item.filters ?? {}).length ? Object.entries(item.filters ?? {}).map(([name, value]) => <div key={name} title={variableHint(name)}>{readable(name)}: {typeof value === "string" ? fieldText(name, value) : String(value)}</div>) : null],
        ["Value storage", item.shape === "vector" ? <DataBlock value={item.vector} /> : item.table_ref],
      ]} />
      <h3 className="type-subhead">Runs and inputs</h3>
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
      <h3 className="type-subhead">How it was made</h3>
      <p>{methodName(recipe)}</p>
      <DataBlock value={recipe} />
      <Details fields={[
        ["Tool", <span key="tool" title={provenance.tool}>{toolName(provenance.tool)}</span>], ["Function version", provenance.function_version],
        ["Computed", dateTime(provenance.computed_at)], ["Made from", provenance.parents?.join(", ")],
        ["Query SHA-256", provenance.query_sha256], ["Arguments SHA-256", provenance.arguments_sha256],
        ["Result SHA-256", provenance.result_sha256],
      ]} />
      {provenance.arguments && <><h3 className="type-subhead">Arguments</h3><FieldBlock value={provenance.arguments} /></>}
      <h3 className="type-subhead">Output file digests</h3>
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
    const passages = await api.search(anchor.replaceAll("-", " "), ["engine", "product", "regulation", "governance", "design_log"]);
    return passages.find((item) => `${item.path}#${item.anchor}${item.commit ? `@${item.commit}` : ""}` === source) ?? null;
  }, { enabled: Boolean(source) });
  return <Drawer title={query.data?.heading ?? "Citation"} description={source ?? "Methodology passage"}
    open={Boolean(source)} onClose={onClose}>
    {query.isFetching && <Waiting>Finding the cited passage</Waiting>}
    <ErrorMessage error={query.error} />
    {query.data && <PassageBody passage={query.data} />}
    {query.data === null && <p>The passage at this exact revision is unavailable in the methodology search results.</p>}
  </Drawer>;
}

function FigureChip({ row, thread, item, onSelect, children, active }: {
  row: Appendix; thread: string; item?: EvidenceItem; onSelect: (item?: EvidenceItem) => void; children: string; active?: boolean;
}) {
  const [hovered, setHovered] = useState(false);
  const evidence = useApiQuery(["evidence", thread, row.evidence_id], (api) => api.evidence(thread, row.evidence_id), { enabled: hovered && !item });
  const found = item ?? evidence.data?.item;
  const tip = <><strong>{figureName(row.label)}</strong><br />{row.run_ids.length === 1 ? "Run" : "Runs"} {row.run_ids.map(shortRun).join(", ")}
    {found && <><br />{basisName(found.basis ?? "none")}{found.step != null && ` · step ${found.step}`}{found.measure && <><br />{variableHint(found.measure)}</>}</>}</>;
  return <Hint text={tip} onOpenChange={setHovered}>
    <button type="button" className="evidence-chip" data-figure-active={active || undefined} onClick={() => onSelect(found)}
      aria-label={`${figureName(row.label)}, ${children}, open evidence`}>{children}<Fingerprint size={12} aria-hidden="true" /></button>
  </Hint>;
}

/** An answer as it was released. Each figure opens its evidence and each citation its source. */
export function AnswerText({ record, evidence = [], onEvidence, activeEvidence }: {
  record: AnswerRecord; evidence?: EvidenceItem[];
  onEvidence?: (id: string, item?: EvidenceItem) => void;
  activeEvidence?: (id: string, item?: EvidenceItem) => boolean;
}) {
  const [selected, setSelected] = useState<{ thread: string; id: string; item?: EvidenceItem } | null>(null);
  const [citation, setCitation] = useState<string | null>(null);
  const mark = (target: string, label: string) => {
    const [, kind, id] = /^#(evidence|citation)-(.+)$/.exec(target) ?? [];
    const row = kind === "evidence" && record.appendix.find((entry) => entry.evidence_id === id);
    const item = evidence.find((entry) => entry.evidence_id === id);
    if (row) return <FigureChip row={row} thread={record.thread_id} item={item} active={activeEvidence?.(id, item)}
      onSelect={(found) => onEvidence ? onEvidence(id, found) : setSelected({ id, item: found, thread: record.thread_id })}>{label}</FigureChip>;
    const source = kind === "citation" && record.citations[Number(id) - 1];
    return source ? <button type="button" className="citation-link" title={source} aria-label={`Open citation ${id}`} onClick={() => setCitation(source)}>[{label}]</button> : label;
  };
  return <>
    <Prose text={linkAnswer(record).markdown} mark={mark} className="max-w-[78ch] text-[15px] break-words" />
    {record.citations.length > 0 && <div className="flex flex-col items-start gap-1">
      <div className="type-overline text-text-3">Sources</div>
      {record.citations.map((source, i) => <button type="button" className={`${link} text-left break-all`} key={source} onClick={() => setCitation(source)}>[{i + 1}] {source.split("#")[0]}</button>)}
    </div>}
    <EvidenceDrawer selected={selected} onClose={() => setSelected(null)} />
    <CitationDrawer source={citation} onClose={() => setCitation(null)} />
  </>;
}
