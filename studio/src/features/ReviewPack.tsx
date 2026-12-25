import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, Download, FileText, ShieldCheck, Trash2 } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { request, useRuns } from "@/api/client";
import type { RunMeta } from "@/api/types";
import { confirmed } from "@/components/confirm";
import { Button, Card, Empty, Field, Input, Notice, Num, PageHeader, Select, Spinner, StatusChip, Unread } from "@/components/ui";
import { cn, fmtDate, fmtPct, fmtTime } from "@/lib/format";
import { columnLabel, productLabel, variableHint } from "@/lib/labels";
import { useStudio } from "@/store/studio";

export interface Finding { rule: string; severity: "blocker" | "review" | "info"; message: string; remedy: string; where: string }
export interface ControlTotal {
  name: string; expected: number | string | null; found: number | string | null;
  difference: number | null; tolerance: number | null; status: "ties" | "does not tie" | "not available"; note: string;
}
export interface Decision { id: string; question: string; why: string; role: string; finding: string | null; state: string }
export interface PackSummary {
  id: string; title: string; created: string; digest: string; products: string[]; run_label: string | null;
  reference_label: string | null; attention: number; open_decisions: number;
}
export interface PackDetail extends PackSummary {
  findings: Finding[]; controls: ControlTotal[]; decisions: Decision[]; files: Record<string, string>;
  corrections: Correction[];
}
export interface Correction {
  id: string; pack_digest: string; decision: string | null; text: string; by: string; at: string;
  answer: string | null; answered_by: string | null; answered_at: string | null; corrected_digest: string | null;
}
export interface Changes {
  prior_title: string; exceptions: number; new_points: Finding[]; changed_points: Finding[];
  repeated_points: Finding[]; resolved_points: Finding[]; failing_controls: string[];
  inputs: { name: string; role: string; change: string }[]; unchanged_inputs: number; column_matching: string;
  results: { product: string; case: string; measure: string; units: string; prior: number | null; value: number | null; change: number | null; relative: number | null }[];
  results_only_in_one: string[];
}
interface PackList { packs: PackSummary[]; damaged: string[]; waiting: Correction[] }
interface Verification { ok: boolean; digest: string | null; files: number; problems: string[] }
interface NewPack { run: string; reference: string | null; title: string; prepared_by: string; include_basis: boolean }

const base = "/api/packs/";
const post = <T,>(path: string, body: unknown = {}) => request<T>(path, { method: "POST", body: JSON.stringify(body) });
const errorText = (error: unknown) => error instanceof Error ? error.message : "Try that action again.";
const figures = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 6 });
const figure = (value: number | string | null) => typeof value === "string"
  ? <span title={value}>{value.slice(0, 16) + (value.length > 16 ? "…" : "")}</span>
  : <Num value={value} format={(number) => figures.format(number)} />;
const plural = (count: number, one: string, many = one + "s") => `${count} ${count === 1 ? one : many}`;

/** What needs a person first: blockers, then points to review. Information comes apart. */
export function splitFindings(findings: Finding[]) {
  const of = (severity: Finding["severity"]) => findings.filter((item) => item.severity === severity);
  return { attention: [...of("blocker"), ...of("review")], information: of("info") };
}

/** A control that could not be checked is never counted as one that ties. */
export function controlSummary(controls: ControlTotal[]) {
  const count = (status: ControlTotal["status"]) => controls.filter((item) => item.status === status).length;
  const failed = count("does not tie"), unknown = count("not available");
  return `${count("ties")} of ${controls.length} tie`
    + (failed ? `, ${failed} ${failed === 1 ? "does" : "do"} not` : "")
    + (unknown ? `, ${unknown} could not be checked` : "");
}

export function runOptions(runs: RunMeta[], without = ""): [string, string][] {
  return runs.filter((run) => run.status === "completed" && run.id !== without)
    .map((run) => [run.id, `${run.label} · ${fmtDate(run.valuation_date)} · ${fmtTime(run.created)}`]);
}

/** The latest earlier pack of the same products: the one a reviewer most likely read last. */
export function likelyPrior(packs: PackSummary[], pack: PackSummary) {
  const same = (item: PackSummary) => [...item.products].sort().join() === [...pack.products].sort().join();
  return packs.filter((item) => item.created < pack.created && same(item))
    .sort((a, b) => b.created.localeCompare(a.created))[0]?.id ?? "";
}

function Problem({ error }: { error: unknown }) {
  return error ? <div role="alert"><Notice tone="error">{errorText(error)}</Notice></div> : null;
}

function Table({ label, headings, numeric = [], children }: {
  label: string; headings: string[]; numeric?: number[]; children: ReactNode;
}) {
  return <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={label}>
    <table className="grid-table w-full tabular-nums">
      <thead><tr>{headings.map((heading, i) =>
        <th key={heading} scope="col" className={numeric.includes(i) ? "num" : undefined}>{heading}</th>)}</tr></thead>
      <tbody>{children}</tbody>
    </table>
  </div>;
}

function CreateCard({ onCreated }: { onCreated: (pack: PackDetail) => void }) {
  const runs = useRuns();
  const { openRun, workspace } = useStudio();
  const [chosen, setChosen] = useState<string>();
  const [reference, setReference] = useState("");
  const [title, setTitle] = useState("");
  const [preparedBy, setPreparedBy] = useState(() => localStorage.getItem("avk-studio-name") ?? "");
  const [basis, setBasis] = useState(false);
  const completed = runOptions(runs.data?.runs ?? []);
  // The run open in Results is the likely one, else the latest of this book; it is still shown before anything is written.
  // A run that was deleted since it was chosen is chosen no longer.
  const listed = (id: string | null | undefined) => (completed.some(([known]) => known === id) ? id ?? "" : "");
  const latest = runs.data?.runs.find((r) => r.status === "completed" && r.workspace === workspace)?.id ?? completed[0]?.[0];
  const run = listed(chosen ?? (listed(openRun) || latest));
  const against = listed(reference);
  const create = useMutation({ mutationFn: (body: NewPack) => post<PackDetail>(base, body), onSuccess: onCreated });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    create.mutate({ run, reference: against || null, title: title.trim(), prepared_by: preparedBy.trim(), include_basis: basis });
  };
  if (!runs.data) return runs.error ? <Unread what="The list of runs" error={runs.error} retry={runs.refetch} busy={runs.isFetching} />
    : <Spinner label="Loading the completed runs" />;
  if (!completed.length) return <Card><Empty icon={<FileText size={30} />} title="No completed run yet">
    A review pack is written from the results of a run. Press Check and run in the top bar first.
  </Empty></Card>;
  return <Card title="Create a review pack" subtitle="Everything a reviewer needs, in one folder and one zip file.">
    <form onSubmit={submit} className="space-y-4">
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Run to review">
          <Select value={run} onChange={(value) => { setChosen(value); if (value === reference) setReference(""); }}
            options={[["", "Choose a completed run"], ...completed]} />
        </Field>
        <Field label="Compare with" hint="Optional: an earlier run, to show what changed">
          <Select value={against} onChange={setReference}
            options={[["", "No reference run"], ...runOptions(runs.data?.runs ?? [], run)]} />
        </Field>
        <Field label="Title"><Input value={title} placeholder="Term book, December 2025" onChange={(event) => setTitle(event.target.value)} /></Field>
        <Field label="Prepared by" hint="Shown as typed. It is not a sign-off.">
          <Input value={preparedBy} onChange={(event) => setPreparedBy(event.target.value)} />
        </Field>
      </div>
      <label className="flex items-start gap-2">
        <input type="checkbox" className="mt-1 accent-accent" checked={basis} onChange={(event) => setBasis(event.target.checked)} />
        <span>Include the assumption tables
          <span className="block type-small text-text-2">Policy rows, policy numbers and folders on this computer are never included.</span></span>
      </label>
      <Problem error={create.error} />
      <Button variant="primary" busy={create.isPending} disabled={!run}>Create review pack</Button>
      {create.isPending && <p role="status" className="type-small text-text-2">Reading the run and checking the totals. This can take a minute for a large book.</p>}
    </form>
  </Card>;
}

function Points({ label, items }: { label: string; items: Finding[] }) {
  return <>{items.map((item, i) => <li key={label + i} className="rounded-lg border-l-4 border-warn bg-surface-2 p-3">
    <p><strong>{label}</strong> · {item.message}</p>{item.remedy && <p className="type-small text-text-2">{item.remedy}</p>}
  </li>)}</>;
}

/** Only the exceptions since the pack the reviewer read last; the rest is one line. */
function ChangesCard({ pack, packs }: { pack: PackDetail; packs: PackSummary[] }) {
  const [chosen, setChosen] = useState<string>();
  const prior = chosen ?? likelyPrior(packs, pack);
  const others = packs.filter((item) => item.id !== pack.id);
  const changes = useQuery({
    queryKey: ["pack-changes", pack.id, prior], enabled: !!prior, retry: false, staleTime: Infinity,
    queryFn: () => request<Changes>(`${base}${pack.id}/changes?prior=${encodeURIComponent(prior)}`),
  });
  if (!others.length) return null;
  const data = changes.data;
  return <Card title="Since an earlier pack" subtitle="What someone who read the earlier pack still has to look at.">
    <Field label="Earlier pack" className="max-w-xl"><Select value={prior} onChange={setChosen} options={[["", "Choose a pack"],
      ...others.map((item): [string, string] => [item.id, `${item.title} · ${fmtTime(item.created)}`])]} /></Field>
    {prior && changes.isLoading && <Spinner label="Comparing the packs" />}
    <div className="mt-3 space-y-3"><Problem error={changes.error} />
      {data && <>
        <p className="type-subhead" role="status">{data.exceptions ? `${plural(data.exceptions, "exception")} to look at.` : "No new point and every control ties."}
          {" "}{plural(data.repeated_points.length, "point")} as before, {data.resolved_points.length} resolved.</p>
        {data.exceptions > 0 && <ul className="space-y-2">
          {data.failing_controls.map((name) => <li key={name} className="rounded-lg border-l-4 border-neg bg-surface-2 p-3"><strong>Control</strong> · {name} does not tie or could not be checked.</li>)}
          <Points label="New" items={data.new_points} /><Points label="Other figures than before" items={data.changed_points} />
        </ul>}
        <p className="type-small">{data.inputs.length ? `Inputs that differ: ${data.inputs.map((item) => `${item.name} (${item.change})`).join(", ")}. ` : "Every input is the same. "}
          {data.inputs.length > 0 && `${plural(data.unchanged_inputs, "input")} are the same. `}{data.column_matching}</p>
        <details><summary>Headline results against the earlier pack</summary>
          <Table label="Headline results against the earlier pack" headings={["Result", "Earlier", "Now", "Change", "Change %"]} numeric={[1, 2, 3, 4]}>
            {data.results.map((item) => <tr key={item.product + item.case + item.measure}>
              <th scope="row" title={variableHint(item.measure)}>{columnLabel(item.measure)}<span className="block type-caption font-normal text-text-2">{[productLabel(item.product), item.case, item.units].filter(Boolean).join(" · ")}</span></th>
              <td className="num">{figure(item.prior)}</td><td className="num">{figure(item.value)}</td><td className="num">{figure(item.change)}</td>
              <td className="num">{fmtPct(item.relative == null ? null : item.relative * 100)}</td></tr>)}
          </Table>
          {data.results_only_in_one.length > 0 && <p className="mt-2 type-small">{data.results_only_in_one.join(", ")}.</p>}
        </details>
      </>}
    </div>
  </Card>;
}

/** Two short fields and a button: used to ask for a correction and to answer one. */
function NoteForm({ label, action, send, children, onDone }: {
  label: string; action: string; send: (by: string, text: string) => Promise<unknown>; children?: ReactNode; onDone: () => void;
}) {
  const [by, setBy] = useState("");
  const [text, setText] = useState("");
  const save = useMutation({ mutationFn: () => send(by.trim(), text.trim()), onSuccess: () => { setText(""); onDone(); } });
  return <form className="space-y-3 rounded-md border p-3" onSubmit={(event) => { event.preventDefault(); save.mutate(); }}>
    <Field label={label}><Input value={text} onChange={(event) => setText(event.target.value)} /></Field>
    {children}
    <Field label="Your name" hint="Shown as typed" className="max-w-xs"><Input value={by} onChange={(event) => setBy(event.target.value)} /></Field>
    <Problem error={save.error} />
    <Button size="sm" busy={save.isPending} disabled={!by.trim() || !text.trim()}>{action}</Button>
  </form>;
}

function AskCard({ pack, onAsked }: { pack: PackDetail; onAsked: () => void }) {
  const [decision, setDecision] = useState("");
  return <Card title="Corrections" subtitle="Ask for something to be corrected or explained. The pack itself never changes: a correction is a new pack.">
    {pack.corrections.length > 0 && <ul className="mb-3 space-y-2">{pack.corrections.map((item) => <li key={item.id} className="rounded-md bg-surface-2 p-3">
      <p><strong>{item.id}</strong>{item.decision ? ` on ${item.decision}` : ""} · {item.text}</p>
      <p className="type-small text-text-2">Asked by {item.by}, {fmtTime(item.at)}</p>
      {item.answer != null ? <p className="mt-1">Answer by {item.answered_by}: {item.answer}{item.corrected_digest && <span className="identifier block break-all">Corrected pack {item.corrected_digest}</span>}</p>
        : <p className="mt-1 type-small text-warn">Waiting for an answer</p>}
    </li>)}</ul>}
    <NoteForm label="What should be corrected or explained?" action="Ask for a correction" onDone={onAsked}
      send={(by, text) => post(base + pack.id + "/requests", { by, text, decision: decision || null })}>
      <Field label="About" className="max-w-xl"><Select value={decision} onChange={setDecision} options={[["", "The pack as a whole"],
        ...pack.decisions.map((item): [string, string] => [item.id, `${item.id} · ${item.finding ? item.why : item.question}`])]} /></Field>
    </NoteForm>
  </Card>;
}

function WaitingCard({ waiting, packs, open, onAnswered }: {
  waiting: Correction[]; packs: PackSummary[]; open: (id: string) => void; onAnswered: () => void;
}) {
  const [corrected, setCorrected] = useState<Record<string, string>>({});
  if (!waiting.length) return null;
  return <Card title={plural(waiting.length, "request") + " waiting for an answer"}>
    <ul className="space-y-3">{waiting.map((item) => {
      const pack = packs.find((entry) => entry.digest === item.pack_digest);
      return <li key={item.id} className="space-y-2">
        <p><strong>{item.id}</strong>{item.decision ? ` on ${item.decision}` : ""} · {item.text}</p>
        <p className="type-small text-text-2">Asked by {item.by}, {fmtTime(item.at)}, about {pack
          ? <button type="button" className="text-accent-text underline" onClick={() => open(pack.id)}>{pack.title}</button> : "a pack that is no longer here"}</p>
        <details><summary>Answer</summary><div className="mt-2">
          <NoteForm label="Answer" action="Send the answer" onDone={onAnswered}
            send={(by, text) => post(`${base}requests/${item.id}/answer`, { by, text, corrected: corrected[item.id] || null })}>
            <Field label="Corrected pack (if you made one)" className="max-w-xl"><Select value={corrected[item.id] ?? ""}
              onChange={(value) => setCorrected({ ...corrected, [item.id]: value })} options={[["", "No new pack"],
                ...packs.filter((entry) => entry.digest !== item.pack_digest).map((entry): [string, string] => [entry.id, `${entry.title} · ${fmtTime(entry.created)}`])]} /></Field>
          </NoteForm></div></details>
      </li>;
    })}</ul>
  </Card>;
}

function PackView({ pack, packs, onDeleted, onAsked }: {
  pack: PackDetail; packs: PackSummary[]; onDeleted: () => void; onAsked: () => void;
}) {
  const [copy, setCopy] = useState<"idle" | "copied" | "refused">("idle");
  useEffect(() => {
    if (copy !== "copied") return;
    const timer = setTimeout(() => setCopy("idle"), 2000);
    return () => clearTimeout(timer);
  }, [copy]);
  const copyDigest = () => Promise.resolve().then(() => navigator.clipboard.writeText(pack.digest)).then(() => setCopy("copied"), () => setCopy("refused"));
  const askRemove = async () => {
    if (await confirmed({ title: "Delete this review pack?", body: `“${pack.title}” and its files are deleted. The run stays.`, action: "Delete", danger: true })) remove.mutate();
  };
  const { attention, information } = splitFindings(pack.findings);
  const verify = useMutation({ mutationFn: () => post<Verification>(base + pack.id + "/verify") });
  const remove = useMutation({
    mutationFn: () => request<null>(base + pack.id, { method: "DELETE" }), onSuccess: onDeleted,
  });
  const link = "inline-flex h-9 items-center gap-1.5 rounded-md border border-border bg-surface px-3.5 font-medium text-text no-underline hover:bg-surface-2";
  return <div className="space-y-4">
    <Card title={pack.title} subtitle={`${fmtTime(pack.created)} · ${pack.run_label ?? "run"}${pack.reference_label ? ` against ${pack.reference_label}` : ""}`}
      actions={<Button size="sm" variant="ghost" icon={<Trash2 size={14} />} busy={remove.isPending}
        onClick={() => void askRemove()}>Delete</Button>}>
      <p className="type-subhead" role="status">
        {attention.length ? `${plural(attention.length, "point")} ${attention.length === 1 ? "needs" : "need"} attention.` : "No finding needs attention."}
        {" "}Control totals: {controlSummary(pack.controls)}. {plural(pack.decisions.length, "decision")} {pack.decisions.length === 1 ? "is" : "are"} open.
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        <a className={"inline-flex h-9 items-center gap-1.5 rounded-md bg-accent px-3.5 font-medium text-on-accent no-underline hover:brightness-110"} href={base + pack.id + "/download"}><Download size={15} aria-hidden="true" />Download the zip to send</a>
        <a className={link} href={base + pack.id + "/report"} target="_blank" rel="noreferrer"><FileText size={15} aria-hidden="true" />Open report</a>
        <Button icon={<ShieldCheck size={15} aria-hidden="true" />} busy={verify.isPending} onClick={() => verify.mutate()}>Check the files</Button>
      </div>
      <Problem error={verify.error ?? remove.error} />
      {verify.data && <div role="status" className="mt-3"><Notice tone={verify.data.ok ? "ok" : "error"}>
        {verify.data.ok ? `${verify.data.files} files are exactly as written.` : verify.data.problems.join(". ")}
      </Notice></div>}
      <div className="mt-4">
        <p className="type-caption text-text-2">Fingerprint of the pack</p>
        <div className="flex flex-wrap items-center gap-2">
          <code className="font-mono text-[12px] break-all">{pack.digest}</code>
          <Button size="sm" icon={copy === "copied" ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />} onClick={() => void copyDigest()}>
            {copy === "copied" ? "Copied" : "Copy"}
          </Button>
        </div>
        {copy === "refused" && <p role="alert" className="mt-1 type-small text-neg">The fingerprint could not be copied. Select it above and copy it yourself.</p>}
        <p className="mt-1 type-small text-text-2">Send it to the reviewer separately. They compare it to see that nothing changed on the way.</p>
      </div>
    </Card>
    <ChangesCard pack={pack} packs={packs} />
    <Card title="What needs attention">
      {attention.length === 0 ? <p>No finding needs a decision beyond the sign-offs.</p> : <ul className="space-y-2">
        {attention.map((item, i) => <li key={i} className={cn("rounded-lg border-l-4 bg-surface-2 p-3", item.severity === "blocker" ? "border-neg" : "border-warn")}>
          <p><strong>{item.severity === "blocker" ? "Blocker" : "Review"}</strong> · {item.message}</p>
          {item.remedy && <p className="type-small text-text-2">{item.remedy}</p>}
        </li>)}
      </ul>}
      {information.length > 0 && <details className="mt-3"><summary>{plural(information.length, "note")} for information</summary>
        <ul className="mt-2 list-disc space-y-1 pl-5 type-small">{information.map((item, i) => <li key={i}>{item.message}</li>)}</ul></details>}
    </Card>
    <Card title="Control totals" subtitle={controlSummary(pack.controls)}>
      <Table label="Control totals" headings={["Control", "Expected", "Found", "Difference", "Result"]} numeric={[1, 2, 3]}>
        {pack.controls.map((item) => <tr key={item.name}>
          <th scope="row"><span className="whitespace-normal">{item.name}</span></th>
          <td className="num">{figure(item.expected)}</td><td className="num">{figure(item.found)}</td><td className="num">{figure(item.difference)}</td>
          <td><StatusChip status={item.status} /></td>
        </tr>)}
      </Table>
    </Card>
    <Card title="Decisions still open" subtitle="This pack records no approval. Sign-offs belong to your own governance process.">
      <Table label="Open decisions" headings={["No.", "Decision", "Why", "Who decides", "State"]}>
        {pack.decisions.map((item) => <tr key={item.id}>
          <th scope="row">{item.id}</th>
          <td><p className="min-w-40 max-w-72 whitespace-normal">{item.question}</p></td>
          <td><p className="min-w-52 max-w-[32rem] whitespace-normal">{item.why}</p></td>
          <td><p className="min-w-32 max-w-52 whitespace-normal">{item.role}</p></td>
          <td>Open</td>
        </tr>)}
      </Table>
    </Card>
    <AskCard pack={pack} onAsked={onAsked} />
  </div>;
}

export function ReviewPackScreen() {
  const cache = useQueryClient();
  const [open, setOpen] = useState<string | null>(null);
  const list = useQuery({ queryKey: ["packs"], queryFn: () => request<PackList>(base), retry: false });
  const detail = useQuery({
    queryKey: ["pack", open], queryFn: () => request<PackDetail>(base + open), enabled: !!open, retry: false,
    staleTime: Infinity, // a written pack never changes; asking for a correction refreshes it
  });
  const view = useRef<HTMLDivElement>(null);
  const shown = detail.data?.id;
  useEffect(() => {
    if (!shown) return;
    view.current?.focus({ preventScroll: true });
    view.current?.scrollIntoView?.({ block: "start", behavior: "smooth" });
  }, [shown]);
  const refresh = () => void cache.invalidateQueries({ queryKey: ["packs"] });
  const noted = () => {
    void cache.invalidateQueries({ queryKey: ["pack"] });
    refresh();
  };
  const packs = list.data?.packs ?? [];
  return <div className="flex min-w-0 flex-col gap-4">
    <PageHeader title="Review pack" subtitle="Hand a completed run to a colleague: scope, inputs, control totals, results, differences and what is still undecided." />
    <WaitingCard waiting={list.data?.waiting ?? []} packs={packs} open={setOpen} onAnswered={noted} />
    <CreateCard onCreated={(pack) => {
      cache.setQueryData(["pack", pack.id], pack);
      setOpen(pack.id);
      refresh();
    }} />
    <div ref={view} tabIndex={-1} className="scroll-mt-2 outline-none">
      {open && !detail.data && (detail.error ? <Unread what="This review pack" error={detail.error} retry={detail.refetch} busy={detail.isFetching}>
        <Button size="sm" onClick={() => setOpen(null)}>Close</Button></Unread> : <Spinner label="Opening the pack" />)}
      {open && detail.data && <PackView key={detail.data.id} pack={detail.data} packs={packs} onAsked={noted} onDeleted={() => {
        cache.removeQueries({ queryKey: ["pack", open] });
        setOpen(null);
        refresh();
      }} />}
    </div>
    <Card title="Earlier packs">
      {!list.data && (list.error ? <Unread what="The list of packs" error={list.error} retry={list.refetch} busy={list.isFetching} /> : <Spinner label="Loading the packs" />)}
      {(list.data?.damaged.length ?? 0) > 0 && <Notice tone="warn">{plural(list.data!.damaged.length, "pack")} cannot be read any more: {list.data!.damaged.join(", ")}.</Notice>}
      {list.data && !packs.length && <p className="text-text-2">Packs you create appear here. They stay when the run is deleted.</p>}
      {packs.length > 0 && <Table label="Earlier packs" headings={["Pack", "Run", "Created", "Needs attention", "Open decisions"]} numeric={[3, 4]}>
        {packs.map((item) => <tr key={item.id} className={cn(item.id === open && "bg-accent-soft")} aria-current={item.id === open || undefined}>
          <th scope="row"><button type="button" className="text-left text-accent-text underline" onClick={() => setOpen(item.id)}>{item.title}</button></th>
          <td><span className="whitespace-normal">{item.run_label}{item.reference_label ? ` against ${item.reference_label}` : ""}</span></td>
          <td>{fmtTime(item.created)}</td><td className="num">{item.attention || "–"}</td><td className="num">{item.open_decisions || "–"}</td>
        </tr>)}
      </Table>}
    </Card>
  </div>;
}
