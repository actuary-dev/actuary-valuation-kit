import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check as Tick, FileUp } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ApiError, useRuns, useWorkspaces } from "@/api/client";
import {
  onboarding, ReaderError, type Basis, type BasisItem, type Check, type Finding,
  type ImportSession, type Linked, type Preview, type Product,
  type SourceOptions,
} from "@/api/onboarding";
import { confirmed } from "@/components/confirm";
import { Button, Card, Chip, Field, Input, inputClass, Notice, Num, PageHeader, Select, Spinner, StatusChip, Unread } from "@/components/ui";
import { cn, fmtDate, runTypeLabel } from "@/lib/format";
import { readable, variableHint } from "@/lib/labels";
import { navigate } from "@/shell/router";
import { useStudio } from "@/store/studio";
import { makeDemo, useQuickRun } from "@/store/quickRun";
import { ColumnsStep } from "./ImportColumns";
import { useReview } from "./RunReview";

const sessionKey = "avk-studio-import";
const steps = ["File", "Columns", "Value"];
const numbers = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 20 });
const number = (value: number) => value !== 0 && Math.abs(value) < 1e-20 ? String(value) : numbers.format(value);
const Figure = ({ value }: { value: number }) => <Num value={value} format={number} />;
const Tie = ({ ties }: { ties: boolean }) => <StatusChip status={ties ? "ties" : "does not tie"} />;
const errorText = (error: unknown) => error instanceof Error ? error.message : "Try that action again.";
export function totalsRows(totals: Preview["totals"]) {
  return totals.map((total) => ({
    ...total, counts: [total.source, total.excluded, total.rejected, total.accepted, total.written],
  }));
}

export function checksTie(preview: Preview) {
  const { source, written, excluded, rejected, blank } = preview.rows;
  return source === written + excluded + rejected + blank
    && preview.totals.every((item) => item.ties)
    && preview.controls.every((item) => item.ties)
    && preview.validation.every((item) => item.severity !== "error")
    && preview.findings.every((item) => item.severity !== "blocker")
    && preview.questions.length === 0;
}

type Task = (work: () => Promise<void>) => Promise<void>;
function Problem({ error }: { error: unknown }) {
  return error ? <div role="alert"><Notice tone="error">{errorText(error)}</Notice></div> : null;
}

function Findings({ items }: { items: Finding[] }) {
  return items.length > 0 && (
    <ul className="space-y-2">
      {items.map((item, i) => <li key={i}>
        <Notice tone={item.severity === "blocker" || item.severity === "error" ? "error" : item.severity === "info" ? "info" : "warn"}>
          {item.message} {item.remedy}
        </Notice>
      </li>)}
    </ul>
  );
}

function Table({ headings, children, numeric = [] }: {
  headings: string[]; children: ReactNode; numeric?: number[];
}) {
  return <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={headings[0] + " table"}>
    <table className="grid-table w-full tabular-nums">
      <thead><tr>{headings.map((label, i) =>
        <th key={label} scope="col" className={numeric.includes(i) ? "num" : undefined}>{label}</th>,
      )}</tr></thead>
      <tbody>{children}</tbody>
    </table>
  </div>;
}

function nextStep(session: ImportSession | null) {
  return session?.confirmed ? 2 : session?.mapping ? 1 : 0;
}

function Stepper({ session, current, open, busy }: {
  session: ImportSession | null; current: number; open: (step: number) => void; busy: boolean;
}) {
  const reached = nextStep(session);
  const done = [!!session?.mapping, !!session?.confirmed, !!session?.linked];
  const results = [
    session?.source && session.name + " · " + number(session.source.rows) + " rows",
    session?.confirmed && session.mapping?.name,
    session?.written && session.preview && number(session.preview.rows.written) + " policies written",
  ];
  return <nav aria-label="Import steps"><ol className="grid grid-cols-3 gap-2">
    {steps.map((label, i) => <li className="min-w-0" key={label}>
      <button type="button" aria-current={current === i ? "step" : undefined}
        className="flex h-full min-h-16 w-full flex-wrap content-start items-center gap-x-1.5 gap-y-2 rounded-lg border bg-surface p-2 sm:p-3 text-left enabled:hover:bg-surface-2 disabled:text-text-2 aria-[current=step]:border-accent aria-[current=step]:bg-accent-soft"
        disabled={busy || i > reached} onClick={() => open(i)}>
        <span className={cn("grid size-6 shrink-0 place-items-center rounded-full type-caption", done[i] ? "bg-pos-soft text-pos" : current === i ? "bg-accent text-on-accent" : "bg-surface-2")}>{done[i] ? <Tick size={13} aria-label="Done" /> : i + 1}</span>
        <span className="type-subhead">{label}</span>
        {results[i] && <span className="w-full break-words type-caption font-normal text-text-2">{results[i]}</span>}
      </button>
    </li>)}
  </ol></nav>;
}

function ReaderDecision({ error, options, update }: {
  error: ReaderError; options: SourceOptions; update: (value: SourceOptions) => void;
}) {
  const { field, choices, message } = error.decision;
  const names = { ",": "Comma", ";": "Semicolon", "\t": "Tab", "|": "Pipe" };
  return <div className="space-y-2">
    <div role="alert"><Notice tone="warn">{message}</Notice></div>
    {field === "header_row"
      ? <Field label="File row with the column names">
          <Input type="number" min={1} value={options.header_row ?? ""} onChange={(event) =>
            update({ ...options, header_row: event.target.value ? Number(event.target.value) : undefined })}
          />
        </Field>
      : <Field label={field === "sheet" ? "Worksheet" : "Column separator"}>
          <Select value={options[field] ?? ""} onChange={(value) => update({ ...options, [field]: value })}
            options={[["", "Choose an option"], ...choices.map((value): [string, string] => [
              String(value), names[String(value) as keyof typeof names] ?? String(value),
            ])]} />
        </Field>}
  </div>;
}

function FileStep({ session, save, advance, run, error, busy, products, unavailable }: {
  session: ImportSession | null; save: (session: ImportSession) => void; advance: () => void;
  run: Task; error: unknown; busy: boolean; products: Product[] | undefined;
  unavailable: { product: string; label: string; reason: string }[];
}) {
  const [file, setFile] = useState<File>();
  const [mode, setMode] = useState<"file" | "path" | "current">(session ? "current" : "file");
  const [path, setPath] = useState("");
  // Most lists are the next month of the last one, so its product is chosen already.
  const books = useWorkspaces();
  const runs = useRuns();
  const own = new Set(books.data?.workspaces.filter((book) => book.origin === "import").map((book) => book.id));
  const usual = runs.data?.runs.filter((item) => own.has(item.workspace)).sort((a, b) => b.created.localeCompare(a.created))[0]?.products[0];
  const [named, setProduct] = useState(session?.mapping?.product);
  const product = named ?? (products?.some((item) => item.product === usual) ? usual! : "");
  const [version, setVersion] = useState<string>();
  const [options, setOptions] = useState<SourceOptions>(session?.mapping?.reader ?? {});
  const [over, setOver] = useState(false);
  const choose = useRef<HTMLInputElement>(null);
  const versions = useQuery({
    queryKey: ["import-mappings", product], queryFn: () => onboarding.mappings(product),
    enabled: !!product && !session?.written, retry: false,
  });
  function selectFile(files: FileList | null) {
    if (!files?.length) return;
    setMode("file");
    setFile(files[0]);
    setOptions({});
  }
  const decision = mode === "current" && error instanceof ReaderError ? error : null;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      let selected = session;
      if (mode !== "current") {
        const replacement = mode === "path" ? await onboarding.fromPath(path) : await onboarding.upload(file!);
        const previous = selected;
        save(replacement);
        selected = replacement;
        setMode("current");
        // The new file is in use already: an old copy that cannot be removed does not hold it up.
        if (previous) await onboarding.remove(previous.id).catch(() => undefined);
      }
      if (!selected) return;
      save(await onboarding.propose(selected.id, { product, options, mapping: version }));
      advance();
    });
  };
  if (session?.written) return <Card title="Source file"><p className="break-all">{session.name}</p></Card>;
  const hasFile = mode === "current" ? !!session : mode === "path" ? !!path.trim() : !!file;
  return <form onSubmit={submit} className="space-y-4">
    <Card title="Your list of policies">
      <div className="flex min-h-36 flex-col items-center justify-center gap-3 rounded-lg border-2 border-dashed border-border-strong bg-surface-2 p-4 text-center data-[over]:border-accent data-[over]:bg-accent-soft"
        data-over={over || undefined} onDragLeave={() => setOver(false)}
        onDragOver={(event) => { event.preventDefault(); if (!busy) setOver(true); }} onDrop={(event) => {
          event.preventDefault();
          setOver(false);
          if (!busy) selectFile(event.dataTransfer.files);
        }}>
        <FileUp size={24} aria-hidden="true" className="text-accent" />
        <p>Drop one CSV, Excel or Parquet file here</p>
        <input ref={choose} type="file" hidden accept=".csv,.txt,.xlsx,.xlsm,.parquet,.pq" aria-label="Choose a file"
          onChange={(event) => { selectFile(event.target.files); event.target.value = ""; }} />
        <div className="flex flex-wrap justify-center gap-2">
          <Button type="button" onClick={() => choose.current?.click()}>Choose a file</Button>
          <Button type="button" onClick={() => { setMode("path"); setOptions({}); }}>Use a file path</Button>
          {session && mode !== "current" && <Button type="button" onClick={() => setMode("current")}>Keep current file</Button>}
        </div>
      </div>
      <div className="mt-3">
        {mode === "path" ? <Field label="Full path on this computer">
          <Input value={path} onChange={(event) => setPath(event.target.value)} />
        </Field> : <p className="font-medium break-all" aria-live="polite">{mode === "file" && file ? file.name : session?.name}</p>}
      </div>
    </Card>
    <Card title="What are these policies?">
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Product">
          <Select value={product} onChange={(value) => { setProduct(value); setVersion(undefined); }}
            disabled={!products}
            options={[["", products ? "Choose a product" : "Loading the products"], ...(products ?? []).map((item): [string, string] => [item.product, item.label])]} />
        </Field>
        {!!versions.data?.mappings.length && <Field label="Columns" hint="Matched as last time when the file has the same columns">
          <Select value={version ?? "auto"} onChange={(value) => setVersion(value === "auto" ? undefined : value)}
            disabled={versions.isLoading}
            options={[
              ["auto", "As last time, if they fit"], ["", "Match them again"],
              ...(versions.data?.mappings ?? []).map((item): [string, string] =>
                [item.id, item.name + " · version " + item.version]),
            ]} />
        </Field>}
      </div>
      {versions.error && <div className="mt-3"><Unread what="The saved column matching" error={versions.error} retry={versions.refetch} busy={versions.isFetching} /></div>}
      {unavailable.length > 0 && <details className="mt-4 type-small text-text-2">
        <summary>Products without file import</summary>
        <ul className="mt-2 list-disc space-y-1 pl-5">{unavailable.map((item) =>
          <li key={item.product}><strong>{item.label}</strong> · {item.reason}</li>)}</ul>
      </details>}
    </Card>
    {decision ? <ReaderDecision error={decision} options={options} update={setOptions} />
      : <Problem error={error instanceof ReaderError ? undefined : error} />}
    <Button variant="primary" busy={busy} disabled={!hasFile || !product || (decision != null && !options[decision.decision.field])}>
      Read the file
    </Button>
  </form>;
}

function Reconciliation({ preview }: { preview: Preview }) {
  const { source, written, excluded, rejected, blank } = preview.rows;
  return <Card title="Reconciliation">
    <p className="mb-3 font-medium tabular-nums">
      {number(source)} read = {number(written)} written + {number(excluded)} left out + {number(rejected)} rejected + {number(blank)} blank
    </p>
    <Table headings={["Total", "Source", "Left out", "Rejected", "Accepted", "In AVK units", "Result"]} numeric={[1, 2, 3, 4, 5]}>
      {totalsRows(preview.totals).map((item) => <tr key={item.field}>
        <th scope="row" title={item.field === "rows" ? undefined : variableHint(item.field)}>{readable(item.field)}{item.unit && <span className="block type-caption font-normal text-text-2">{item.unit}</span>}
          {!!item.unreadable_rows && <span className="block type-caption text-warn">{number(item.unreadable_rows)} unreadable</span>}</th>
        {item.counts.map((value, i) => <td key={i} className="num"><Figure value={value} />
          {i === 4 && item.written_unit && <span className="block type-caption text-text-2">{item.written_unit}</span>}</td>)}
        <td><Tie ties={item.ties} /></td>
      </tr>)}
    </Table>
    {preview.controls.length > 0 && <div className="mt-3">
      <Table headings={["Source control", "Expected", "Found", "Difference", "Result"]} numeric={[1, 2, 3]}>
        {preview.controls.map((control, i) => <tr key={i}>
          <th scope="row">{control.name === "rows" ? "Rows" : control.name}</th>
          <td className="num"><Figure value={control.expected} /></td><td className="num"><Figure value={control.found} /></td>
          <td className="num"><Figure value={control.difference} /></td>
          <td><Tie ties={control.ties} /></td>
        </tr>)}
      </Table>
    </div>}
  </Card>;
}

/** What each rule for a row means, and what to do about it. */
const REJECTED: Record<string, [string, string]> = {
  "identifier missing": ["No policy number", "Give each policy a number in your file."],
  "identifier repeated": ["The same policy number more than once", "Keep one row per policy, or number them apart."],
  "value missing": ["Empty", "Fill in the value in your file, or press Start again and give one value for every row."],
  "unreadable date": ["Not a date in the form you chose", "Correct the date in your file, or press Start again and choose how dates are written."],
  "unreadable number": ["Not a number", "Correct the value in your file. Leave out text such as units."],
  "unreadable converted amount": ["Not a number after the change of scale", "Check the amount in your file and the scale you chose."],
  "not a whole number": ["Has decimals where a whole number is needed", "Correct the value, or choose another column."],
  "whole number outside supported range": ["Far too large", "Correct the value in your file."],
  "months do not make whole years": ["Months that do not make whole years", "Correct the term, or choose years as its unit."],
  "negative or zero value": ["Zero or below, or outside the range", "Correct the value in your file."],
  "code has no mapping": ["A code that was given no meaning", "Press Start again and say what the code means."],
  "payment term exceeds policy term": ["Longer than the policy term or the deferral period", "Correct one of the two terms in your file."],
  "matured before valuation date": ["The cover ended before the valuation date", "Leave these policies out of your file, or choose an earlier date."],
};

function ReviewDetails({ session, preview }: { session: ImportSession; preview: Preview }) {
  return <>
    {(preview.rejections.length > 0 || preview.exclusions.length > 0) && <Card title="Rows outside the book">
      {preview.rejections.length > 0 && <>
        <Table headings={["Input", "What is wrong", "What to do", "Rows", "First data row"]} numeric={[3, 4]}>
          {preview.rejections.map((item, i) => <tr key={i}>
            <th scope="row">{item.field}</th><td>{REJECTED[item.rule]?.[0] ?? item.rule}</td><td>{REJECTED[item.rule]?.[1] ?? "Correct these rows in your file, then import it again."}</td><td className="num">{number(item.rows)}</td><td className="num">{number(item.first_row)}</td>
          </tr>)}
        </Table>
        <a className="mt-3 inline-block text-accent-text underline" href={onboarding.rejected(session.id)}>Download rejected rows and reasons</a>
      </>}
      {preview.exclusions.length > 0 && <div className="mt-3">
        <Table headings={["Input", "Source code", "Reason for leaving out", "Rows"]} numeric={[3]}>
          {preview.exclusions.map((item, i) => <tr key={i}><th scope="row">{item.field}</th><td>{item.code}</td><td>{item.reason}</td><td className="num">{number(item.rows)}</td></tr>)}
        </Table>
      </div>}
    </Card>}
    <Findings items={[...preview.findings, ...preview.validation]} />
    {preview.examples.length > 0 && <Card title="In your file and in AVK" subtitle="Sample rows, with policy numbers masked">
      {preview.examples.slice(0, 8).map((example, i) => <details key={i} className="border-b py-2">
        <summary>Data row {number(example.row)} · {example.reason}</summary>
        <Table headings={["Input", "In your file", "In AVK"]}>
          {[...new Set([...Object.keys(example.source), ...Object.keys(example.avk)])].map((key) =>
            <tr key={key}><th scope="row">{key}</th><td className={typeof example.source[key] === "number" ? "num" : ""}>{String(example.source[key] ?? "")}</td>
              <td className={typeof example.avk[key] === "number" ? "num" : ""}>{String(example.avk[key] ?? "")}</td></tr>)}
        </Table>
      </details>)}
    </Card>}
  </>;
}

/** The same day a month on; the end of a month goes to the end of the next. */
export function monthAfter(day: string): string {
  const [year, month, date] = day.split("-").map(Number);
  const last = (m: number) => new Date(Date.UTC(year, m, 0)).getUTCDate();
  return new Date(Date.UTC(year, month, date === last(month) ? last(month + 1) : Math.min(date, last(month + 1)))).toISOString().slice(0, 10);
}

/** Values the policies: the date and assumptions, the check of the rows, then the run. */
function ValueStep({ session, product, run, save, error, busy }: {
  session: ImportSession; product: Product; run: Task; save: (data: ImportSession) => void; error: unknown; busy: boolean;
}) {
  const written = !!session.written;
  const bases = useQuery({ queryKey: ["import-bases", product.product], queryFn: () => onboarding.bases(product.product), retry: false, enabled: !session.linked });
  const sets = (bases.data?.bases ?? []).filter((item) => !item.roll_forward);
  const nameOf = (item: Basis) => item.workspace + "/" + item.file;
  const [typed, setDate] = useState(session.check?.valuation_date);
  const [chosen, setChosen] = useState<string>();
  const [accepted, accept] = useState(false);
  const [controls, setControls] = useState<Record<string, string>>(
    Object.fromEntries((session.check?.controls ?? []).map((item) => [item.name, String(item.expected)])),
  );
  const [reason, setReason] = useState("");
  const cache = useQueryClient();
  const studio = useStudio();
  const quick = useQuickRun();
  const review = useReview((state) => state.show);
  // The plain valuation of the open book is taken, else the newest one; the list offers the others.
  const plain = sets.filter((item) => item.run_type === "Valuation" && !item.cases);
  // Next month's list goes on from last month's book: its assumptions, and its result to compare with.
  const books = useWorkspaces();
  const runs = useRuns();
  const last = books.data?.workspaces.find((book) => book.id === session.follows);
  const lastRun = last && runs.data?.runs.find((item) => item.workspace === last.id && item.status === "completed" && item.run_type === "Valuation");
  const picked = chosen === undefined ? plain.find((item) => item.workspace === last?.id) ?? plain.find((item) => item.workspace === studio.workspace) ?? plain.at(-1) ?? (sets.length === 1 ? sets[0] : undefined) : sets.find((item) => nameOf(item) === chosen);
  const lastDate = lastRun?.valuation_date ?? plain.find((item) => item.workspace === last?.id)?.valuation_date;
  const date = typed ?? (lastDate ? "" : picked?.valuation_date) ?? "";
  const other = !!picked && !!date && picked.valuation_date !== date;
  const [carried, carry] = useState(""); // the assumptions and the date they are also used for
  const asked = picked ? `${nameOf(picked)} ${date}` : "";
  const basis = useQuery({ queryKey: ["import-basis", picked?.workspace, picked?.file, product.product],
    queryFn: () => onboarding.basis(picked!.workspace, picked!.file, product.product), enabled: !!picked, retry: false });
  const items = basis.data?.items ?? [];
  const demonstration = items.some((item) => item.origin === "demonstration");
  const figures = ["rows", ...product.fields.filter((item) => item.kind === "amount").map((item) => item.name)];
  const check: Check = { valuation_date: date, controls: figures.filter((name) => controls[name]?.trim())
    .map((name) => ({ name, expected: Number(controls[name]), tolerance: 0 })) };
  const checked = !!session.check && JSON.stringify(session.check.controls) === JSON.stringify(check.controls)
    && session.check.valuation_date === date;
  const preview = written || checked ? session.preview : null;
  const sound = preview ? checksTie(preview) : false;
  const ready = sound && (written || !preview!.rows.rejected || !!reason.trim());
  const write = async () => {
    const saved = written ? session : await onboarding.write(session.id, check, reason);
    save(saved);
    return saved;
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      if (session.linked) return finish(session.linked);
      if (!preview) return save(await onboarding.preview(session.id, check));
      await write();
      await finish(await onboarding.use(session.id, picked!.workspace, picked!.file, accepted, other));
    });
  };
  const finish = async (linked: Linked) => {
    void cache.invalidateQueries({ queryKey: ["workspaces"] });
    const outcome = await quick.start(linked.workspace, linked.run_file, "import");
    localStorage.removeItem(sessionKey);
    studio.setWorkspace(linked.workspace, linked.run_file);
    if (outcome?.is === "started") {
      void cache.invalidateQueries({ queryKey: ["runs"] });
      studio.setOpenRun(outcome.run);
      return navigate("results");
    }
    navigate("setup");
    if (outcome) review();
  };
  const invent = () => run(async () => {
    const id = await makeDemo(product.product);
    await cache.invalidateQueries({ queryKey: ["import-bases"] });
    void cache.invalidateQueries({ queryKey: ["workspaces"] });
    setChosen(id + "/valuation.json");
  });
  return <form onSubmit={submit} className="space-y-4">
    {!session.linked && <Card title="Assumptions and date">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Assumptions">
          <Select value={picked ? nameOf(picked) : ""} disabled={bases.isLoading} onChange={(value) => { setChosen(value); accept(false); }}
            options={[["", bases.isLoading ? "Looking for assumptions" : sets.length ? "Choose assumptions" : "None yet"],
              ...sets.map((item): [string, string] => [nameOf(item), [item.name, sets.filter((x) => x.workspace === item.workspace).length > 1 && (item === plain[0] ? "Valuation" : `${runTypeLabel(item.run_type ?? "")} (${item.file})`), item.valuation_date && fmtDate(item.valuation_date)].filter(Boolean).join(" · ")])]} />
        </Field>
        <Field label="Valuation date">
          <Input type="date" value={date} onChange={(event) => setDate(event.target.value)} required disabled={written} />
          {lastDate && !date && !written && <span className="mt-1.5 flex flex-wrap items-center gap-1.5">
            <Button type="button" size="sm" onClick={() => setDate(monthAfter(lastDate))}>{fmtDate(monthAfter(lastDate))}</Button>
            <Button type="button" size="sm" onClick={() => setDate(lastDate)}>{fmtDate(lastDate)} again</Button>
          </span>}
        </Field>
      </div>
      <div className="mt-3 space-y-3" aria-live="polite">
        {bases.error && <Unread what="The assumptions" error={bases.error} retry={bases.refetch} busy={bases.isFetching} />}
        {bases.data && !sets.length && <Notice>No linked folder has assumptions for {product.label}. Link one from Books, or take invented ones for a first look.
          <Button type="button" size="sm" className="mt-2 block" onClick={() => void invent()}>Use invented assumptions</Button></Notice>}
        {other && <Notice tone="warn">These assumptions are for {fmtDate(picked!.valuation_date!)}, and your policies are valued on {fmtDate(date)}. {!written && <>
          Choose another set, <button type="button" className="underline" onClick={() => navigate("workspace")}>link the book that holds one</button>, or <button type="button" className="underline" onClick={() => setDate(picked!.valuation_date!)}>value at {fmtDate(picked!.valuation_date!)}</button>, or keep them.</>}
          <label className="mt-2 flex items-start gap-2 text-text"><input type="checkbox" className="mt-1 accent-accent" checked={carried === asked} onChange={(event) => carry(event.target.checked ? asked : "")} />
            Use the assumptions of {fmtDate(picked!.valuation_date!)} unchanged, interest rates included</label></Notice>}
        {basis.error && <Unread what="The assumptions" error={basis.error} retry={basis.refetch} busy={basis.isFetching} />}
        {items.length > 0 && <details><summary>The {items.length} tables these assumptions hold</summary><div className="mt-2"><BasisChecklist items={items} /></div></details>}
      </div>
      <details className="mt-3" open={!written && !!session.check?.controls.length || undefined}>
        <summary>Totals from the source system, to compare (optional)</summary>
        <p className="my-2 type-small text-text-2">Enter totals in the units of your file. The row count leaves out blank rows.</p>
        <div className="grid gap-3 sm:grid-cols-2">
          {figures.map((item) => <Field key={item} label={item === "rows" ? "Row count" : readable(item)}>
            <Input type="number" step={item === "rows" ? 1 : "any"} min={item === "rows" ? 0 : undefined}
              className="text-right tabular-nums" value={controls[item] ?? ""} disabled={written}
              onChange={(event) => setControls({ ...controls, [item]: event.target.value })} />
          </Field>)}
        </div>
      </details>
    </Card>}
    <span role="status" className="sr-only">{preview && !written && `The policies are checked. ${number(preview.rows.written)} can be valued, ${number(preview.rows.rejected)} rejected.${sound ? "" : " Some rows or totals do not agree."}`}</span>
    {preview && <>
      <Reconciliation preview={preview} />
      <ReviewDetails session={session} preview={preview} />
      {!sound && <Notice tone="error">Some rows or totals do not agree. Correct the file, or the totals you entered, and check again.</Notice>}
      {preview.rows.rejected > 0 && !written && <Field label="Why can valuation go ahead without the rejected rows?">
        <textarea className={inputClass + " min-h-18 py-2"} value={reason} onChange={(event) => setReason(event.target.value)} required />
      </Field>}
    </>}
    {session.written && <details className="type-small text-text-2"><summary>The policies are saved</summary>
      <p className="mt-2 break-all">{session.written.policy_file}</p>
      <p className="mt-1 break-all">Fingerprint (SHA-256): <span className="identifier">{session.written.fingerprint}</span></p>
    </details>}
    {demonstration && !session.linked && <label className="flex items-start gap-2 rounded-md border border-warn/30 bg-warn-soft p-3">
      <input type="checkbox" className="mt-1 accent-accent" checked={accepted} onChange={(event) => accept(event.target.checked)} />
      I understand these are invented demonstration assumptions
    </label>}
    <Problem error={error} />
    <div className="flex flex-wrap items-center gap-2">
      <Button variant="primary" busy={busy} disabled={!session.linked && (!date || (!!preview && (!ready || !picked || (other && carried !== asked) || !items.length || (demonstration && !accepted))))}>
        {preview && busy ? "Saving, checking and starting" : session.linked || preview ? lastRun ? `Value and compare with ${fmtDate(lastRun.valuation_date)}` : "Value these policies" : "Check the policies"}
      </Button>
      {preview && !written && <Button type="button" disabled={!ready || busy} onClick={() => void run(async () => void (await write()))}>Only save the policies</Button>}
      {!date && !session.linked && <span className="type-small text-text-2">Choose the valuation date first.</span>}
      {preview && ready && !picked && <span className="type-small text-text-2">Choose the assumptions first.</span>}
    </div>
  </form>;
}

function BasisChecklist({ items }: { items: BasisItem[] }) {
  return <ul className="space-y-2">
    {items.map((item) => <li key={item.name} className="rounded-md border p-3">
      <p className="font-medium" title={variableHint(item.name)}>{readable(item.name)}{item.origin === "demonstration" && <Chip tone="warn" className="ml-2">Demonstration</Chip>}
        {item.present === false && <Chip tone="bad" className="ml-2">File missing</Chip>}</p>
      <p className="break-words type-small text-text-2">{item.meaning}</p>
      {item.file && <p className="identifier break-all">{item.file}</p>}
    </li>)}
  </ul>;
}

export function ImportScreen() {
  const [resume, setResume] = useState(() => localStorage.getItem(sessionKey));
  const [session, setSession] = useState<ImportSession | null>(null);
  const [step, setStep] = useState(0);
  // One action at a time: idle -> working -> idle, or failed with its reason until the next one.
  const [activity, setActivity] = useState<{ is: "idle" } | { is: "working" } | { is: "failed"; error: unknown }>({ is: "idle" });
  const working = useRef(false);
  const busy = activity.is === "working";
  const error = activity.is === "failed" ? activity.error : undefined;
  const heading = useRef<HTMLHeadingElement>(null);
  const focusOnOpen = useRef(false);
  const catalog = useQuery({ queryKey: ["import-products"], queryFn: onboarding.products, retry: false });
  const cache = useQueryClient();
  const previous = useQuery({ queryKey: ["import-session", resume],
    queryFn: () => onboarding.get(resume!), enabled: !!resume, retry: false, refetchOnWindowFocus: false });
  const current = session ?? previous.data ?? null;
  // What the page shows: the import itself, or what became of the last one it should reopen.
  const gone = previous.error instanceof ApiError && previous.error.status === 404;
  const view = current || !resume || gone ? "open" : previous.error ? "unread" : "reopening";
  useEffect(() => {
    if (previous.data) setStep(nextStep(previous.data));
  }, [previous.data]);
  useEffect(() => {
    if (focusOnOpen.current) heading.current?.focus();
    focusOnOpen.current = false;
  }, [step]);
  function open(index: number) {
    focusOnOpen.current = true;
    if (!working.current) setActivity({ is: "idle" });
    setStep(index);
  }
  function save(result: ImportSession) {
    localStorage.setItem(sessionKey, result.id);
    setSession(result);
  }
  const run: Task = async (work) => {
    if (working.current) return;
    working.current = true;
    setActivity({ is: "working" });
    try {
      await work();
      setActivity({ is: "idle" });
    } catch (error) {
      setActivity({ is: "failed", error });
    } finally {
      working.current = false;
    }
  };
  const askReset = async () => {
    const lost = current?.mapping && !current.linked;
    if (lost && !(await confirmed({ title: "Start again?", action: "Start again", danger: true,
      body: current.written ? `The import of ${current.name} is closed. The policy book it wrote stays on disk, but no run uses it yet.`
        : `The column matching and the checks of ${current.name} are discarded. Your own file is not changed.` }))) return;
    void reset();
  };
  const reset = () => run(async () => {
    const id = current?.id ?? resume;
    if (id) {
      try { await onboarding.remove(id); } catch (failure) {
        if (!(failure instanceof ApiError) || failure.status !== 404) throw failure;
      }
    }
    localStorage.removeItem(sessionKey);
    setResume(null);
    setSession(null);
    open(0);
    setResetKey((key) => key + 1);
  });
  const [resetKey, setResetKey] = useState(0);
  const products = catalog.data?.products ?? [];
  const product = products.find((item) => item.product === current?.mapping?.product);
  return <div className="flex w-full min-w-0 max-w-6xl flex-col gap-4">
    <PageHeader title="Import policies" subtitle="From your own list to a valuation in three steps. Your file is only read, never changed."
      actions={(current || view === "unread") && <Button type="button" onClick={() => void askReset()} disabled={busy}>Start again</Button>} />
    {gone && !session && <Notice>The last import is no longer here. Start with a file.</Notice>}
    <Stepper session={current} current={step} open={open} busy={busy || view !== "open"} />
    {view === "reopening" ? <Spinner label="Reopening the last import" /> : view === "unread"
      ? <><Unread what="The last import" error={previous.error} retry={previous.refetch} busy={previous.isFetching} /><Problem error={error} /></>
      : <>
        {catalog.error && <Unread what="The list of products" error={catalog.error} retry={catalog.refetch} busy={catalog.isFetching} />}
        {catalog.data && !products.length && <Notice>No products are available for file import.</Notice>}
        <h2 ref={heading} tabIndex={-1} className="sr-only">Step {step + 1} of 3 · {steps[step]}</h2>
        <fieldset disabled={busy} aria-busy={busy} className="min-w-0">
          {step === 0 && <FileStep key={resetKey} session={current} save={save} advance={() => open(1)}
            run={run} error={error} busy={busy} products={catalog.data?.products} unavailable={catalog.data?.unavailable ?? []} />}
          {step === 1 && current?.mapping && product && <ColumnsStep session={current} product={product} busy={busy}
            error={error} change={(answers) => run(async () => save(await onboarding.answer(current.id, answers)))}
            accept={(answers, by, name) => run(async () => {
              const next = answers.length ? await onboarding.answer(current.id, answers) : current;
              save(next);
              if (next.questions?.length) return; // an answer can open another question, such as premium factors
              save(await onboarding.confirm(current.id, by, name));
              void cache.invalidateQueries({ queryKey: ["import-mappings", current.mapping!.product] });
              open(2);
            })} />}
          {step === 2 && current && product && <ValueStep session={current} product={product} error={error} busy={busy} run={run} save={save} />}
        </fieldset>
      </>}
  </div>;
}
