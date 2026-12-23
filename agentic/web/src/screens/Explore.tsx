import { ChartNoAxesCombined, Pin as PinIcon, Search } from "lucide-react";
import { useRef, useState } from "react";
import { useApi, useApiQuery } from "@/api/provider";
import type { AnswerRecord, EvidenceItem } from "@/api/types";
import { EvidenceDrawer } from "@/components/Evidence";
import { Button, ErrorMessage, Field, PageTitle, Panel, Select } from "@/components/ui";
import { equivalentFigure, isValuation } from "@/lib/explorer";
import { Selection } from "@/components/Selection";
import { figureChoice, resolvePair, selectionPayload } from "@/lib/selection";
import { useDraft } from "@/lib/useDraft";
import { dateTime, productName } from "@/lib/format";
import { basisName, shortRun } from "@/lib/names";
import { ExploreBoard, views, type BoardView, type Pin } from "./ExploreBoard";
import { ExploreChat, type FigureSelection } from "./ExploreChat";
import "./explore.css";

export function Explore({ id }: { id?: string }) {
  const threadId = id === "new" ? undefined : id;
  const [pins, setPins] = useState<Pin[]>([]);
  const [name, setName] = useState<BoardView>("Bases");
  return <ThreadExplorer key={threadId ?? ""} {...{ threadId, name, setName, pins, setPins }} />;
}

function ThreadExplorer({ threadId, name, setName, pins, setPins }: {
  threadId?: string; name: BoardView; setName: (name: BoardView) => void;
  pins: Pin[]; setPins: React.Dispatch<React.SetStateAction<Pin[]>>;
}) {
  const { workspace } = useApi();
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
  const [active, setActive] = useState<FigureSelection>();
  const [drawer, setDrawer] = useState(false);
  const { draft, edit, beginSubmit, sending } = useDraft(threadId);
  const [conflict, setConflict] = useState<string>();
  const composer = useRef<HTMLTextAreaElement>(null);

  const valuations = (catalogue.data ?? []).filter(isValuation);
  const products = [...new Set([
    ...valuations.flatMap((run) => run.products),
    ...(catalogue.data ?? []).filter((run) => run.run_type === "Sensitivities").flatMap((run) => run.products),
  ])].sort();
  const capped = (catalogue.data?.length ?? 0) >= 500;
  const inferredProduct = current?.selection?.selection.product ??
    current?.answer?.extra?.selection?.product ?? (products.includes("UNIT_LINKED") ? "UNIT_LINKED" : products[0] ?? "");
  const scope = resolvePair(inferredProduct, valuations, draft.choice, current?.selection, capped || Boolean(threadId && !current));
  const { product } = scope;
  const candidates = valuations.filter((run) => run.products.includes(product))
    .sort((a, b) => a.valuation_date.localeCompare(b.valuation_date));
  const missing = (id: string) => catalogue.isSuccess && !candidates.some((run) => run.run_id === id);
  const selection = selectionPayload(scope, workspace);
  const opening = draft.choice?.opening ?? scope.opening?.run_id ?? "";
  const closing = draft.choice?.closing ?? scope.closing?.run_id ?? "";
  const pair = selection ? { product, run_a: selection.opening_run_id, run_b: selection.closing_run_id } : undefined;
  const partial = !selection && Boolean(opening || closing);

  function select(selection: FigureSelection, fromChat = false) {
    setActive(selection);
    setDrawer(true);
    if (!fromChat || !selection.item) return;
    const item = selection.item;
    const fn = item.provenance.function ?? "";
    if (fn.includes("crossbasis")) setName("Bases");
    else if (fn.includes("sensitivity.") || item.filters?.stress) setName("Sensitivities");
    else if (item.filters?.step || item.measure?.includes("_bridge.")) setName("Movement");
  }

  function ask(selection: FigureSelection) {
    const item = selection.item;
    const runs = item?.provenance.run_ids ?? selection.runs ?? [];
    const measure = item?.measure ?? selection.measure ?? undefined;
    const basis = item?.basis ?? selection.basis ?? undefined;
    const choice = figureChoice(runs, valuations, item?.filters?.product ?? selection.product, measure, basis);
    if (choice) {
      setConflict(undefined);
      edit({ text: `Explain ${measure ?? "this figure"}.`, choice });
    } else {
      setConflict(`This figure uses ${runs.length ? runs.join(", ") : "runs without recorded IDs"}. ` +
        "The figure does not identify an opening and closing valuation for one product. The question scope is unchanged.");
    }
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
  function runOptions(id: string) {
    return <>
      <option value="">Choose a valuation</option>
      {id && !candidates.some((run) => run.run_id === id) &&
        <option value={id}>{id}{missing(id) && " · not in the current list"}</option>}
      {candidates.map((run) => <option key={run.run_id} value={run.run_id}>
        {dateTime(run.valuation_date)} · run {shortRun(run.run_id)}
      </option>)}
    </>;
  }
  return <div className="page explorer-page">
    <PageTitle title="Results explorer">Follow an audited answer from conversation to figures.</PageTitle>
    <ErrorMessage error={threads.error ?? thread.error ?? catalogue.error ?? answers.error} />
    <div className="explorer-layout">
      <ExploreChat threads={threads.data ?? []} thread={threadId} view={current} error={thread.error} answers={answers.data ?? []}
        form={{ text: draft.text, set: (text) => edit({ ...draft, text }), ref: composer,
          selection, blocked: partial, beginSubmit, sending,
          scope: <div aria-live="polite" className="stack-small">
            {selection ? <>
              <Selection {...scope} missing={missing} />
              {(selection.measure || selection.basis) && <span>
                {[selection.measure, selection.basis && basisName(selection.basis)].filter(Boolean).join(" · ")}
              </span>}
              <Button tone="ghost" className="self-start" onClick={() => { setConflict(undefined); edit({ ...draft, choice: null }); }}>Remove</Button>
            </> : <span>{partial ? "Choose different opening and closing valuations in date order, or remove the selection." :
              current?.selection ? "No selection will be sent. A follow-up uses this thread’s bound valuations." :
                "No selection will be sent. The service will ask which valuations to compare when there is more than one possibility."}</span>}
            {partial && <Button tone="ghost" className="self-start" onClick={() => edit({ ...draft, choice: null })}>Remove</Button>}
            {conflict && <p>{conflict}</p>}
          </div>,
        }} active={active} onChart={(record, evidence) => pin(record, undefined, evidence)}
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
            <Field label="Product"><Select value={product} onChange={(event) => {
              setConflict(undefined);
              const product = event.target.value;
              const defaults = resolvePair(product, valuations, undefined, undefined, capped);
              edit({ ...draft, choice: { product, opening: defaults.opening?.run_id ?? "",
                closing: defaults.closing?.run_id ?? "" } });
            }}>
              {!product && <option value="">No products</option>}
              {[...new Set([product, ...products].filter(Boolean))].map((code) =>
                <option value={code} key={code}>{productName(code)}</option>)}
            </Select></Field>
            <Field label="Opening valuation"><Select value={opening} onChange={(event) =>
              edit({ ...draft, choice: { product, opening: event.target.value, closing } })}>
              {runOptions(opening)}
            </Select></Field>
            <Field label="Closing valuation"><Select value={closing} onChange={(event) =>
              edit({ ...draft, choice: { product, opening, closing: event.target.value } })}>
              {runOptions(closing)}
            </Select></Field>
          </div>}
          {capped && <p className="muted" role="status">The run list reached 500 entries and may be incomplete.</p>}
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
