import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Download, FileText, ShieldCheck, Trash2 } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { request, useRuns } from "@/api/client";
import type { RunMeta } from "@/api/types";
import { Button, Card, Empty, Field, Input, Notice, PageHeader, Select, Spinner } from "@/components/ui";
import { cn } from "@/lib/format";
import { useStudio } from "@/store/studio";

export interface Finding { rule: string; severity: "blocker" | "review" | "info"; message: string; remedy: string; where: string }
export interface ControlTotal {
  name: string; expected: number | string | null; found: number | string | null;
  difference: number | null; tolerance: number | null; status: "ties" | "does not tie" | "not available"; note: string;
}
export interface Decision { id: string; question: string; why: string; role: string; finding: string | null; state: string }
export interface PackSummary {
  id: string; title: string; created: string; digest: string; run_label: string | null;
  reference_label: string | null; attention: number; open_decisions: number;
}
export interface PackDetail extends PackSummary {
  findings: Finding[]; controls: ControlTotal[]; decisions: Decision[]; files: Record<string, string>;
}
interface Verification { ok: boolean; digest: string | null; files: number; problems: string[] }
interface NewPack { run: string; reference: string | null; title: string; prepared_by: string; include_basis: boolean }

const base = "/api/packs/";
const post = <T,>(path: string, body: unknown = {}) => request<T>(path, { method: "POST", body: JSON.stringify(body) });
const errorText = (error: unknown) => error instanceof Error ? error.message : "Try that action again.";
const when = (iso: string) => iso.slice(0, 16).replace("T", " ") + " UTC";
const figures = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 6, signDisplay: "negative" });
const figure = (value: number | string | null) => value == null ? "—" : typeof value === "string" ? value.slice(0, 16) + (value.length > 16 ? "…" : "") : figures.format(value);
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
    .map((run) => [run.id, `${run.label} · ${run.valuation_date} · ${run.created.slice(0, 16).replace("T", " ")}`]);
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
  const current = useStudio((state) => state.openRun);
  const [chosen, setChosen] = useState<string>();
  const [reference, setReference] = useState("");
  const [title, setTitle] = useState("");
  const [preparedBy, setPreparedBy] = useState("");
  const [basis, setBasis] = useState(false);
  const completed = runOptions(runs.data?.runs ?? []);
  // The run open in Results is the likely one; it is still shown before anything is written.
  const run = chosen ?? (completed.some(([id]) => id === current) ? current ?? "" : "");
  const create = useMutation({ mutationFn: (body: NewPack) => post<PackDetail>(base, body), onSuccess: onCreated });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    create.mutate({ run, reference: reference || null, title: title.trim(), prepared_by: preparedBy.trim(), include_basis: basis });
  };
  if (runs.isLoading) return <Spinner label="Loading finished runs" />;
  if (runs.error) return <div className="space-y-2"><Problem error={runs.error} />
    <Button onClick={() => void runs.refetch()}>Retry</Button></div>;
  if (!completed.length) return <Card><Empty title="No finished run yet">
    Run a valuation first. A review pack is written from its results.
  </Empty></Card>;
  return <Card title="Create a review pack" subtitle="Everything a reviewer needs, in one folder and one zip file.">
    <form onSubmit={submit} className="space-y-4">
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Run to review">
          <Select value={run} onChange={(value) => { setChosen(value); if (value === reference) setReference(""); }}
            options={[["", "Choose a finished run"], ...completed]} />
        </Field>
        <Field label="Read it against (optional)" hint="An earlier run. The pack then shows what changed.">
          <Select value={reference} onChange={setReference}
            options={[["", "No reference run"], ...runOptions(runs.data?.runs ?? [], run)]} />
        </Field>
        <Field label="Title"><Input value={title} placeholder="Term book, December 2025" onChange={(event) => setTitle(event.target.value)} /></Field>
        <Field label="Prepared by" hint="Shown as stated. It is not a sign-off.">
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

function PackView({ pack, onDeleted }: { pack: PackDetail; onDeleted: () => void }) {
  const [copied, setCopied] = useState(false);
  const { attention, information } = splitFindings(pack.findings);
  const verify = useMutation({ mutationFn: () => post<Verification>(base + pack.id + "/verify") });
  const remove = useMutation({
    mutationFn: () => request<null>(base + pack.id, { method: "DELETE" }), onSuccess: onDeleted,
  });
  const link = "inline-flex h-9 items-center gap-1.5 rounded-md border border-border bg-surface px-3.5 font-medium text-text no-underline hover:bg-surface-2";
  return <div className="space-y-4">
    <Card title={pack.title} subtitle={`${when(pack.created)} · ${pack.run_label ?? "run"}${pack.reference_label ? ` against ${pack.reference_label}` : ""}`}
      actions={<Button size="sm" variant="ghost" icon={<Trash2 size={14} />} busy={remove.isPending}
        onClick={() => confirm("Delete this review pack? The run is not affected.") && remove.mutate()}>Delete</Button>}>
      <p className="type-subhead" role="status">
        {attention.length ? `${plural(attention.length, "point")} ${attention.length === 1 ? "needs" : "need"} attention.` : "No finding needs attention."}
        {" "}Control totals: {controlSummary(pack.controls)}. {plural(pack.decisions.length, "decision")} {pack.decisions.length === 1 ? "is" : "are"} open.
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        <a className={link} href={base + pack.id + "/report"} target="_blank" rel="noreferrer"><FileText size={15} aria-hidden="true" />Open report</a>
        <a className={link} href={base + pack.id + "/download"}><Download size={15} aria-hidden="true" />Download zip</a>
        <Button icon={<ShieldCheck size={15} aria-hidden="true" />} busy={verify.isPending} onClick={() => verify.mutate()}>Check the files</Button>
      </div>
      <Problem error={verify.error ?? remove.error} />
      {verify.data && <div role="status" className="mt-3"><Notice tone={verify.data.ok ? "ok" : "error"}>
        {verify.data.ok ? `${verify.data.files} files are exactly as written.` : verify.data.problems.join(". ")}
      </Notice></div>}
      <div className="mt-4">
        <p className="type-caption text-text-2">Fingerprint of the pack</p>
        <div className="flex flex-wrap items-center gap-2">
          <code className="break-all type-small">{pack.digest}</code>
          <Button size="sm" icon={<Copy size={13} aria-hidden="true" />} onClick={() => void navigator.clipboard.writeText(pack.digest).then(() => setCopied(true))}>
            {copied ? "Copied" : "Copy"}
          </Button>
        </div>
        <p className="mt-1 type-small text-text-2">Send it to the reviewer separately. They compare it to see that nothing changed on the way.</p>
      </div>
    </Card>
    <Card title="What needs attention">
      {attention.length === 0 ? <p>No finding needs a decision beyond the sign-offs.</p> : <ul className="space-y-2">
        {attention.map((item, i) => <li key={i} className={cn("rounded-md border-l-4 bg-surface-2 p-3", item.severity === "blocker" ? "border-neg" : "border-warn")}>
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
          <td className={item.status === "ties" ? "text-pos" : item.status === "does not tie" ? "font-semibold text-neg" : "text-text-2"}>
            {item.status === "ties" ? "Ties" : item.status === "does not tie" ? "Does not tie" : "Not checked"}</td>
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
  </div>;
}

export function ReviewPackScreen() {
  const cache = useQueryClient();
  const [open, setOpen] = useState<string | null>(null);
  const list = useQuery({ queryKey: ["packs"], queryFn: () => request<{ packs: PackSummary[]; damaged: string[] }>(base), retry: false });
  const detail = useQuery({
    queryKey: ["pack", open], queryFn: () => request<PackDetail>(base + open), enabled: !!open, retry: false,
    staleTime: Infinity, // a written pack never changes
  });
  const view = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (detail.data) view.current?.focus({ preventScroll: true });
    if (detail.data) view.current?.scrollIntoView?.({ block: "start", behavior: "smooth" });
  }, [detail.data]);
  const refresh = () => void cache.invalidateQueries({ queryKey: ["packs"] });
  const packs = list.data?.packs ?? [];
  return <div className="flex min-w-0 flex-col gap-4">
    <PageHeader title="Review pack" subtitle="Hand a finished run to a colleague: scope, inputs, control totals, results, differences and what is still undecided." />
    <CreateCard onCreated={(pack) => {
      cache.setQueryData(["pack", pack.id], pack);
      setOpen(pack.id);
      refresh();
    }} />
    <div ref={view} tabIndex={-1} className="scroll-mt-2 outline-none">
      {open && detail.isLoading && <Spinner label="Opening the pack" />}
      {open && <Problem error={detail.error} />}
      {open && detail.data && <PackView key={detail.data.id} pack={detail.data} onDeleted={() => {
        cache.removeQueries({ queryKey: ["pack", open] });
        setOpen(null);
        refresh();
      }} />}
    </div>
    <Card title="Earlier packs">
      {list.isLoading && <Spinner label="Loading packs" />}
      <Problem error={list.error} />
      {(list.data?.damaged.length ?? 0) > 0 && <Notice tone="warn">{plural(list.data!.damaged.length, "pack")} cannot be read any more: {list.data!.damaged.join(", ")}.</Notice>}
      {list.data && !packs.length && <p className="text-text-2">Packs you create appear here. They stay when the run is deleted.</p>}
      {packs.length > 0 && <Table label="Earlier packs" headings={["Pack", "Run", "Created", "Needs attention", "Open decisions"]} numeric={[3, 4]}>
        {packs.map((item) => <tr key={item.id} aria-current={item.id === open || undefined}>
          <th scope="row"><button type="button" className="text-left text-accent-text underline" onClick={() => setOpen(item.id)}>{item.title}</button></th>
          <td><span className="whitespace-normal">{item.run_label}{item.reference_label ? ` against ${item.reference_label}` : ""}</span></td>
          <td>{when(item.created)}</td><td className="num">{item.attention}</td><td className="num">{item.open_decisions}</td>
        </tr>)}
      </Table>}
    </Card>
  </div>;
}
