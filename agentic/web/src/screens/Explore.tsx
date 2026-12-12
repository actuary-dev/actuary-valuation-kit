import { ChartNoAxesCombined, Pin as PinIcon, Search } from "lucide-react";
import { useRef, useState } from "react";
import { useApiQuery } from "@/api/provider";
import type { AnswerRecord, EvidenceItem } from "@/api/types";
import { EvidenceDrawer } from "@/components/Evidence";
import { Button, ErrorMessage, Field, PageTitle, Panel, Select } from "@/components/ui";
import { equivalentFigure, fields, isValuation, scopedQuestion } from "@/lib/explorer";
import { dateTime, productName } from "@/lib/format";
import { ExploreBoard, views, type BoardView, type Pin } from "./ExploreBoard";
import { ExploreChat, type FigureSelection } from "./ExploreChat";
import "./explore.css";

export function Explore({ id }: { id?: string }) {
  const threadId = id === "new" ? undefined : id;
  const threads = useApiQuery(["threads"], (api) => api.threads(), { refetchInterval: 10_000 });
  const thread = useApiQuery(["thread", threadId], (api) => api.thread(threadId!), {
    enabled: !!threadId,
    refetchInterval: (query) => {
      const status = query.state.data?.summary.status;
      return status === "running" ? 1500 : status === "awaiting_human" ? 5000 : false;
    },
  });
  const answers = useApiQuery(["answers"], (api) => api.answers());
  const catalogue = useApiQuery(["runs", "explorer"], (api) => api.runs({ limit: 500, kind: "engine_run" }));
  const current = thread.data;
  const [name, setName] = useState<BoardView>("Bases");
  const [active, setActive] = useState<FigureSelection>();
  const [drawer, setDrawer] = useState(false);
  const [pins, setPins] = useState<Pin[]>([]);
  const [scoping, setScoping] = useState({ product: "", a: "", b: "" });
  const [question, setQuestion] = useState("");
  const composer = useRef<HTMLTextAreaElement>(null);

  const valuations = (catalogue.data ?? []).filter(isValuation);
  const products = [...new Set([
    ...valuations.flatMap((run) => run.products),
    ...(catalogue.data ?? []).filter((run) => run.run_type === "Sensitivities").flatMap((run) => run.products),
  ])].sort();
  const answerProducts = current?.scope?.products;
  const scopedProducts = Array.isArray(answerProducts) ? answerProducts.filter((value): value is string =>
    typeof value === "string" && products.includes(value)) : [];
  const scopeRuns = fields(current?.scope?.run_ids);
  const answerProduct = scopedProducts.find((code) => scopeRuns?.[`${code}:opening_capital`] &&
    scopeRuns?.[`${code}:closing_capital`]) ?? scopedProducts[0];
  const product = scoping.product || (typeof answerProduct === "string" ? answerProduct : "") ||
    (products.includes("UNIT_LINKED") ? "UNIT_LINKED" : products[0] ?? "");
  const candidates = valuations.filter((run) => run.products.includes(product))
    .sort((a, b) => b.valuation_date.localeCompare(a.valuation_date));
  const bound = (role: "opening" | "closing", explicit: string) =>
    candidates.find((run) => run.run_id === (explicit || scopeRuns?.[`${product}:${role}_valuation`]));
  const close = bound("closing", scoping.b) ?? candidates[0];
  const open = bound("opening", scoping.a) ?? candidates.find((run) => run.run_id !== close?.run_id &&
    run.valuation_date < (close?.valuation_date ?? "") && (!close?.template_lineage || run.template_lineage === close.template_lineage)) ??
    candidates.find((run) => run.run_id !== close?.run_id);
  const pair = open && close ? { product, run_a: open.run_id, run_b: close.run_id } : undefined;

  function select(selection: FigureSelection, fromChat = false) {
    setActive(selection);
    setDrawer(true);
    if (!fromChat || !selection.item) return;
    const item = selection.item;
    if (selection.record?.answer_id === current?.answer?.answer_id) {
      setScoping({ product: "", a: "", b: "" });
    }
    const fn = item.provenance.function ?? "";
    if (fn.includes("crossbasis")) setName("Bases");
    else if (fn.includes("sensitivity.") || item.filters?.stress) setName("Sensitivities");
    else if (item.filters?.step || item.measure?.includes("_bridge.")) setName("Movement");
  }

  function ask(selection: FigureSelection) {
    const item = selection.item;
    const runs = selection.runs ?? item?.provenance.run_ids ??
      (pair ? [pair.run_a, pair.run_b] : []);
    const itemProduct = item?.filters?.product;
    setQuestion(scopedQuestion(selection.product || itemProduct || product,
      selection.measure || item?.measure || item?.label || "this figure",
      selection.basis || item?.basis || "none", runs));
    setDrawer(false);
    // Return focus after the drawer restores its trigger.
    window.setTimeout(() => composer.current?.focus(), 0);
  }

  function pin(record: AnswerRecord, selection?: FigureSelection, chartEvidence?: EvidenceItem[]) {
    if (record.status !== "answered") return;
    setPins((old) => {
      const previous = old.find((item) => item.record.answer_id === record.answer_id);
      const figures = previous?.figures ?? [];
      const next = {
        record, chart: !selection || Boolean(previous?.chart),
        figures: selection && !figures.some((item) => item.id === selection.id) ? [...figures, selection] : figures,
        chartEvidence: chartEvidence ?? previous?.chartEvidence,
      };
      return [next, ...old.filter((item) => item.record.answer_id !== record.answer_id)];
    });
    setDrawer(false);
    setName("Compare answers");
  }

  const released = current?.answer && current.answer.status === "answered" ? current.answer : undefined;
  const actionRecord = active?.record ?? (active?.item && current?.evidence?.some((item) =>
    released?.evidence_ids.includes(item.evidence_id) && equivalentFigure(item, active.item!)) ? released : undefined);
  const runOptions = candidates.map((run) => <option key={run.run_id} value={run.run_id}>
    {dateTime(run.valuation_date)} · {run.run_id.slice(-8)}</option>);
  return <div className="page explorer-page">
    <PageTitle title="Results explorer">Follow an audited answer from conversation to figures.</PageTitle>
    <ErrorMessage error={threads.error ?? thread.error ?? catalogue.error ?? answers.error} />
    <div className="explorer-layout">
      <ExploreChat threads={threads.data ?? []} thread={threadId} view={current} answers={answers.data ?? []}
        form={{ text: question, set: setQuestion, ref: composer }} active={active} onChart={(record, evidence) => pin(record, undefined, evidence)}
        onThread={() => { setQuestion(""); setActive(undefined); }}
        onFigure={(figure) => select(figure, true)} />
      <section className="explorer-board" aria-labelledby="explorer-board-title">
        <Panel className="explorer-board-controls">
          <h2 id="explorer-board-title"><ChartNoAxesCombined size={19} /> Results board</h2>
          <div className="tabs explorer-tabs" aria-label="Results views">
            {views.map((view) => <button type="button" key={view} aria-pressed={view === name} onClick={() => setName(view)}>
              {view}{view === "Compare answers" && pins.length > 0 ? ` (${pins.length})` : ""}
            </button>)}
          </div>
          {name !== "Compare answers" && <div className="explorer-scope">
            <Field label="Product"><Select value={product} onChange={(event) =>
              setScoping({ product: event.target.value, a: "", b: "" })}>
              {!products.length && <option value="">No products</option>}
              {products.map((code) => <option value={code} key={code}>{productName(code)}</option>)}
            </Select></Field>
            {name !== "Sensitivities" && <>
              <Field label="Opening valuation"><Select value={open?.run_id ?? ""} onChange={(event) =>
                setScoping({ product, a: event.target.value, b: close?.run_id ?? "" })}>
                {!open && <option value="">Unavailable</option>}{runOptions}
              </Select></Field>
              <Field label="Closing valuation"><Select value={close?.run_id ?? ""} onChange={(event) =>
                setScoping({ product, a: open?.run_id ?? "", b: event.target.value })}>
                {!close && <option value="">Unavailable</option>}{runOptions}
              </Select></Field>
            </>}
          </div>}
        </Panel>
        <section className="explorer-view" aria-label={name}>
          <ExploreBoard name={name} scope={pair} ctx={{ product, active, select, ask }}
            thread={current} answers={answers.data ?? []} pins={pins}
            remove={(answerId) => setPins((old) => old.filter((item) => item.record.answer_id !== answerId))} />
        </section>
      </section>
    </div>
    <EvidenceDrawer selected={drawer ? active ?? null : null} onClose={() => setDrawer(false)}
      actions={(item) => <div className="line explorer-evidence-actions">
        <Button onClick={() => ask({ ...active, id: item.evidence_id, item })}><Search size={16} />Ask about this</Button>
        {actionRecord && <Button onClick={() => pin(actionRecord, { ...active, id: item.evidence_id, item })}>
          <PinIcon size={16} />Pin figure</Button>}
      </div>} />
  </div>;
}
