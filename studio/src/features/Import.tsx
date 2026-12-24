import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check as Tick, FileUp } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ApiError, useRunFiles, useWorkspaces } from "@/api/client";
import {
  onboarding, ReaderError, type BasisItem, type Check, type FieldMapping, type Finding,
  type ImportSession, type PolicyField, type Preview, type Product, type Question,
  type SourceOptions,
} from "@/api/onboarding";
import { confirmed } from "@/components/confirm";
import { Button, Card, Chip, Field, Input, inputClass, Notice, Num, PageHeader, Select, Spinner, StatusChip, Unread } from "@/components/ui";
import { cn } from "@/lib/format";
import { inside, readable, variableHint } from "@/lib/labels";
import { navigate } from "@/shell/router";
import { useStudio } from "@/store/studio";

const sessionKey = "avk-studio-import";
const steps = ["File", "Columns", "Check", "Use"];
const numbers = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 20 });
const number = (value: number) => value !== 0 && Math.abs(value) < 1e-20 ? String(value) : numbers.format(value);
const Figure = ({ value }: { value: number }) => <Num value={value} format={number} />;
const Tie = ({ ties }: { ties: boolean }) => <StatusChip status={ties ? "ties" : "does not tie"} />;
const errorText = (error: unknown) => error instanceof Error ? error.message : "Try that action again.";
/** The engine's question with the AVK input in plain words: "supply sum_assured" asks for the sum assured. */
const said = (text: string, field: string) => text.replace(new RegExp(`\\b(for|supply) ${field.replace(/\W/g, "\\$&")}\\b`), (_, link: string) => `${link} ${inside(readable(field))}`);
const keyFor = (question: Question) => question.field + "/" + question.kind;

export function orderQuestions(questions: Question[]) {
  const priority: Question["kind"][] = [
    "column", "constant", "identifier", "codes", "status", "currency",
    "date_format", "number_format", "unit", "scale", "modal_factors", "confirm",
  ];
  return [...questions].sort((a, b) => priority.indexOf(a.kind) - priority.indexOf(b.kind));
}

/** A column a question already asks about needs no second question; plain matches go together. */
export function splitQuestions(questions: Question[]) {
  const asked = new Set(questions.filter((item) => item.kind !== "confirm").map((item) => item.field));
  const open = questions.filter((item) => item.kind !== "confirm" || !asked.has(item.field));
  const plain = (item: Question) => item.kind === "confirm" && item.field !== "unused";
  return { matches: open.filter(plain), single: orderQuestions(open.filter((item) => !plain(item))) };
}

export function matchingState(mapping: FieldMapping, needsAnswer: boolean) {
  if (needsAnswer) return "Needs an answer";
  if (mapping.absent || (mapping.source == null && mapping.constant == null)) return "Left out";
  return mapping.confirmed ? "Matched" : "Proposed";
}

const MATCH_TONE = { "Needs an answer": "warn", "Left out": "neutral", Matched: "ok", Proposed: "info" } as const;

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
type Changes = { field: string; changes: Record<string, unknown> }[];
type Answer = (field: string, changes: Record<string, unknown>) => Promise<void>;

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
  return session?.written ? 3 : session?.confirmed ? 2 : session?.mapping ? 1 : 0;
}

function Stepper({ session, current, open, busy }: {
  session: ImportSession | null; current: number; open: (step: number) => void; busy: boolean;
}) {
  const reached = nextStep(session);
  const done = [!!session?.mapping, !!session?.confirmed, !!session?.written, !!session?.linked];
  const results = [
    session?.source && session.name + " · " + number(session.source.rows) + " rows",
    session?.confirmed && session.mapping?.name,
    session?.written && session.preview && number(session.preview.rows.written) + " policies written",
    session?.linked && session.linked.run_file,
  ];
  return <nav aria-label="Import steps"><ol className="grid grid-cols-2 gap-2 sm:grid-cols-4">
    {steps.map((label, i) => <li className="min-w-0" key={label}>
      <button type="button" aria-current={current === i ? "step" : undefined}
        className="flex h-full min-h-16 w-full flex-wrap content-start items-center gap-2 rounded-lg border bg-surface p-3 text-left enabled:hover:bg-surface-2 disabled:text-text-2 aria-[current=step]:border-accent aria-[current=step]:bg-accent-soft"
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
  const [product, setProduct] = useState(session?.mapping?.product ?? "");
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
    <Card title="Choose the policy extract">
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
    <Card title="Product and saved column matching">
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Product">
          <Select value={product} onChange={(value) => { setProduct(value); setVersion(undefined); }}
            disabled={!products}
            options={[["", products ? "Choose a product" : "Loading the products"], ...(products ?? []).map((item): [string, string] => [item.product, item.label])]} />
        </Field>
        {product && <Field label="Saved column matching" hint="The latest saved version whose columns fit is used, if there is one">
          <Select value={version ?? "auto"} onChange={(value) => setVersion(value === "auto" ? undefined : value)}
            disabled={versions.isLoading}
            options={[
              ["auto", "Use the latest that fits"], ["", "Match from this file"],
              ...(versions.data?.mappings ?? []).map((item): [string, string] =>
                [item.id, item.name + " · version " + item.version]),
            ]} />
        </Field>}
      </div>
      {versions.isLoading && <Spinner label="Looking for saved column matches" />}
      {!versions.isLoading && versions.data?.mappings.length === 0 && <p className="mt-2 type-small text-text-2">No saved column matching for this product yet.</p>}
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
      Find column matches
    </Button>
  </form>;
}

type Decision = { choice: string; text: string };

/** Accepted AVK values without a second spelling of the same meaning. */
export function distinctValues(values: Record<string, string>) {
  return Object.entries(values).filter(([, label], i, all) => all.findIndex((other) => other[1] === label) === i);
}

/** One decision for each source code, applied together. */
function CodeTable({ question, field, mapping, answer }: {
  question: Question; field?: PolicyField; mapping: FieldMapping; answer: Answer;
}) {
  const [decisions, setDecisions] = useState<Record<string, Decision>>({});
  const targets = distinctValues(field?.values ?? {});
  const codes = question.options.map((item) => String(item.value));
  const suggestions = question.options.filter((item) => item.suggested != null);
  const decided = (code: string) => {
    const item = decisions[code];
    return !!item?.choice && (targets.some(([value]) => value === item.choice) || !!item.text.trim());
  };
  const update = (code: string, change: Partial<Decision>) => setDecisions((all) => ({
    ...all, [code]: { ...(all[code] ?? { choice: "", text: "" }), ...change },
  }));
  function apply() {
    const mapped = { ...mapping.codes }, left = { ...mapping.exclude };
    for (const code of codes) {
      const { choice, text } = decisions[code];
      if (choice === "exclude") left[code] = text.trim();
      else mapped[code] = choice === "map" ? text.trim() : choice;
    }
    void answer(question.field, { codes: mapped, exclude: left, confirmed: true });
  }
  return <>
    {!targets.length && field?.meaning && <p className="type-small text-text-2">{field.meaning} Enter the value your assumption tables use.</p>}
    {suggestions.length > 0 && <Button type="button" size="sm" onClick={() => suggestions.forEach((item) => {
      const known = targets.find(([value]) => value === String(item.suggested))
        ?? targets.find(([, label]) => label === field?.values[String(item.suggested)]);
      update(String(item.value), { choice: known?.[0] ?? "map", text: known ? "" : String(item.suggested) });
    })}>Fill in {suggestions.length === 1 ? "the suggestion" : `${suggestions.length} suggestions`}</Button>}
    <Table headings={["Source code", "Rows", "AVK value, or why the rows are left out"]} numeric={[1]}>
      {question.options.map((item) => {
        const code = String(item.value), decision = decisions[code];
        return <tr key={code}>
          <th scope="row">{item.label}</th><td className="num">{item.evidence.match(/[\d,]+/)?.[0] ?? "n/a"}</td>
          <td><div className="flex flex-wrap items-center gap-2">
            <Select className="w-auto min-w-52" label={"Decision for " + item.label} value={decision?.choice ?? ""}
              onChange={(choice) => update(code, { choice })} options={[["", "Choose a value"],
                ...targets.map(([value, label]): [string, string] => [value, label === value ? label : `${label} (${value})`]),
                ...(targets.length ? [] : [["map", "Enter an AVK value"] as [string, string]]), ["exclude", "Leave out these rows"]]} />
            {(decision?.choice === "exclude" || decision?.choice === "map") && <Input className="w-auto min-w-52 flex-1"
              aria-label={(decision.choice === "exclude" ? "Reason to leave out " : "AVK value for ") + item.label}
              placeholder={decision.choice === "exclude" ? "Reason, for example lapsed" : "Value"}
              value={decision.text} onChange={(event) => update(code, { text: event.target.value })} />}
          </div></td>
        </tr>;
      })}
    </Table>
    <Button type="button" size="sm" disabled={!codes.every(decided)} onClick={apply}>Apply these {codes.length === 1 ? "values" : `${codes.length} decisions`}</Button>
  </>;
}

/** Plain column matches, shown together and confirmed with one deliberate click. */
function MatchesCard({ questions, fields, mapping, confirm, error }: {
  questions: Question[]; fields: PolicyField[]; mapping: Record<string, FieldMapping>;
  confirm: () => void; error: unknown;
}) {
  return <Card title={questions.length === 1 ? "Check this match" : `Check these ${questions.length} matches`}
    subtitle="To use another column, change it under All inputs below">
    <Problem error={error} />
    <Table headings={["AVK input", "Meaning", "Column in your file", "Why"]}>
      {questions.map((question) => <tr key={question.field}>
        <th scope="row" title={variableHint(question.field)}>{readable(question.field)}</th>
        <td><p className="min-w-42 max-w-80 whitespace-normal">{fields.find((item) => item.name === question.field)?.meaning}</p></td>
        <td className="font-medium">{mapping[question.field]?.source}</td>
        <td><p className="min-w-42 max-w-80 whitespace-normal">{question.reason}
          {question.options.length > 0 && <span className="block">Read as {question.options.map((item) => item.label).join(" or ")}.</span>}</p></td>
      </tr>)}
    </Table>
    <Button type="button" size="sm" className="mt-3" onClick={confirm}>
      {questions.length === 1 ? "Confirm this match" : `Confirm all ${questions.length} matches`}
    </Button>
  </Card>;
}

function QuestionCard({ question, field, mapping, columns, answer, error }: {
  question: Question; field: PolicyField | undefined; mapping: FieldMapping | undefined;
  columns: string[]; answer: Answer; error: unknown;
}) {
  const group = useId();
  const [selected, setSelected] = useState("");
  const [constant, setConstant] = useState("");
  const [pivot, setPivot] = useState("");
  const [numberFormat, setNumberFormat] = useState("");
  const [factors, setFactors] = useState<Record<string, string>>({});
  const { kind, options } = question;
  const columnQuestion = ["column", "status", "currency", "constant"].includes(kind);
  const chooseSource = columnQuestion && (kind === "column" || !mapping?.source);
  const choices = chooseSource
    ? [...options, ...columns.filter((column) => !options.some((option) => option.value === column)).map(
      (column) => ({ value: column, label: column, evidence: "", suggested: null }),
    )]
    : options;
  const option = selected !== "" && selected !== "constant" ? choices[Number(selected)] : undefined;
  const dateFormats = option ? [option.value].flat().map(String) : [];
  const needsPivot = kind === "date_format" && dateFormats.some((format) => format.includes("%y"));
  const needsNumberFormat = kind === "column" && !!mapping?.source && option?.value === mapping.source && !mapping.number_format;
  const showOptions = choices.length > 0 && kind !== "modal_factors" && !(kind === "confirm" && question.field === "unused");
  const constantAllowed = chooseSource && kind !== "column";
  const factorKeys = options.map((item) => String(item.value));
  const canSubmit = kind === "modal_factors"
    ? factorKeys.length > 0 && factorKeys.every((key) => Number(factors[key]) > 0)
    : (showOptions || constantAllowed ? !!option || (selected === "constant" && !!constant.trim()) : true)
      && (!needsPivot || (Number.isInteger(Number(pivot)) && Number(pivot) >= 1 && Number(pivot) <= 9900))
      && (!needsNumberFormat || !!numberFormat);
  function apply() {
    let changes: Record<string, unknown> = { confirmed: true };
    if (chooseSource) {
      changes = selected === "constant" ? { constant: constant.trim(), source: null, confirmed: true }
        : { source: option?.value, confirmed: kind === "column" && option?.value === mapping?.source };
    }
    if ((kind === "unit" || kind === "scale" || kind === "number_format") && option) {
      // The question named the column and the input, so its answer also confirms the match.
      changes = { [kind]: option.value, confirmed: true };
    }
    if (kind === "date_format") changes = { date_formats: dateFormats, century_pivot: needsPivot ? Number(pivot) : null, confirmed: true };
    if (kind === "modal_factors") changes = { confirmed: true, modal_factors: {
      ...mapping?.modal_factors, ...Object.fromEntries(factorKeys.map((key) => [key, Number(factors[key])])),
    } };
    if (needsNumberFormat) changes = { ...changes, number_format: numberFormat };
    void answer(question.field, changes);
  }
  return <Card>
    <fieldset className="space-y-3">
      <legend className="type-subhead">{said(question.prompt, question.field)}</legend>
      {question.reason && <p className="type-small text-text-2">{said(question.reason, question.field)}</p>}
      <Problem error={error} />
      {kind === "codes" && mapping ? <CodeTable key={options.map((item) => item.value).join("\n")}
        question={question} field={field} mapping={mapping} answer={answer} /> : <>
        {showOptions && <div className="grid gap-2">
          {choices.map((item, i) => {
            const suggested = question.suggested != null && JSON.stringify(item.value) === JSON.stringify(question.suggested);
            return <label key={i} className={cn("flex cursor-pointer items-start gap-2 rounded-md border p-2.5 hover:bg-surface-2", selected === String(i) && "border-accent bg-accent-soft/60 hover:bg-accent-soft")}>
              <input type="radio" name={group} className="mt-1 accent-accent" checked={selected === String(i)}
                onChange={() => setSelected(String(i))} />
              <span>{item.label}{suggested && <Chip tone="info" className="ml-2">Suggested</Chip>}
                {item.evidence && <span className="block type-small text-text-2">{item.evidence}</span>}
              </span>
            </label>;
          })}
        </div>}
        {constantAllowed && <label className="flex gap-2"><input type="radio" name={group} className="accent-accent"
          checked={selected === "constant"} onChange={() => setSelected("constant")} /> Use one value for every row</label>}
        {selected === "constant" && <Field label="Value for every row">
          {field && Object.keys(field.values).length > 0
            ? <Select value={constant} onChange={setConstant} options={[
              ["", "Choose a value"], ...Object.entries(field.values).map(([key, label]): [string, string] => [key, label]),
            ]} />
            : <Input value={constant} onChange={(event) => setConstant(event.target.value)} />}
        </Field>}
        {needsPivot && <Field label="First year of two-digit dates" hint="With 1930, 29 is read as 2029 and 30 as 1930">
          <Input type="number" value={pivot} onChange={(event) => setPivot(event.target.value)} min={1} max={9900} />
        </Field>}
        {needsNumberFormat && <Field label="Number format">
          <Select value={numberFormat} onChange={setNumberFormat} options={[
            ["", "Choose a format"], ["plain", "Decimal point, no digit grouping"],
            ["comma_thousands", "1,234.56"], ["indian", "1,23,456.78"], ["decimal_comma", "1.234,56"],
          ]} />
        </Field>}
        {kind === "modal_factors" && (factorKeys.length ? <div className="grid grid-cols-2 gap-3">
          {factorKeys.map((key) => <Field key={key} label={"Factor for " + key + " instalments per year"}>
            <Input type="number" min={0} step="any" value={factors[key] ?? ""}
              onChange={(event) => setFactors({ ...factors, [key]: event.target.value })} />
          </Field>)}
        </div> : <p>Answer the premium frequency question first.</p>)}
        {kind === "confirm" && question.field === "unused" && <p>{options.map((item) => item.label).join(", ")}</p>}
        <Button type="button" size="sm" disabled={!canSubmit} onClick={apply}>
          {showOptions || constantAllowed || kind === "modal_factors" || needsNumberFormat ? "Apply answer" : "Yes, confirm"}
        </Button>
      </>}
    </fieldset>
  </Card>;
}

function ColumnsStep({ session, product, answer, confirm, error, busy }: {
  session: ImportSession; product?: Product; answer: (answers: Changes) => Promise<void>; confirm: (by: string, name: string) => void;
  error: unknown; busy: boolean;
}) {
  const mapping = session.mapping!;
  const { matches, single } = splitQuestions(session.questions ?? []);
  const left = single.length + (matches.length ? 1 : 0);
  const [name, setName] = useState(mapping.name);
  const [by, setBy] = useState(mapping.confirmed_by ?? "");
  const [answering, setAnswering] = useState<string>();
  const inQuestion = new Set((session.questions ?? []).map((item) => item.field));
  const found = Object.values(mapping.fields).filter((item) => item.source != null || item.constant != null).length;
  const change = (key: string, field: string, changes: Record<string, unknown>) => {
    setAnswering(key);
    return answer([{ field, changes }]);
  };
  return <div className="space-y-4">
    <p className="type-subhead" role="status">{found} of {Object.keys(mapping.fields).length} inputs have a column. {left ? `${left} ${left === 1 ? "question" : "questions"} left.` : "Every question is answered."}</p>
    {session.reused && <Notice>Using saved column matching “{mapping.name}”, version {mapping.version}. Review any new questions from this file.</Notice>}
    <Findings items={session.source?.findings ?? []} />
    {matches.length > 0 && <MatchesCard questions={matches} fields={product?.fields ?? []} mapping={mapping.fields}
      error={answering === "matches" ? error : undefined} confirm={() => {
        setAnswering("matches");
        void answer(matches.map((item) => ({ field: item.field, changes: { confirmed: true } })));
      }} />}
    {single.map((question) => <QuestionCard key={keyFor(question)} question={question}
      field={product?.fields.find((item) => item.name === question.field)}
      mapping={mapping.fields[question.field]} columns={session.source?.columns ?? []}
      error={answering === keyFor(question) ? error : undefined}
      answer={(field, changes) => change(keyFor(question), field, changes)} />)}
    <Card title="All inputs">
      {answering === "inputs" && <Problem error={error} />}
      <Table headings={["AVK input", "Meaning", "Source column", "Reason", "Unit", "State"]}>
        {Object.entries(mapping.fields).map(([key, item]) => <tr key={key}>
          <th scope="row" title={variableHint(key)}>{readable(key)}</th>
          <td><p className="min-w-42 max-w-64 whitespace-normal">{product?.fields.find((field) => field.name === key)?.meaning}</p></td>
          <td>{session.written ? item.source ?? (item.constant == null ? "Not in the file" : "Every row: " + item.constant)
            : <Select className="w-auto min-w-44" label={"Column for " + inside(readable(key))} value={item.source ?? ""}
              onChange={(source) => void change("inputs", key, source
                ? { source, constant: null, absent: false, confirmed: false }
                : { source: null, constant: null, absent: true })}
              options={[["", item.constant == null ? "Not in my file" : "Every row: " + item.constant],
                ...(session.source?.columns ?? []).map((column): [string, string] => [column, column])]} />}</td>
          <td><p className="min-w-36 max-w-56 whitespace-normal">{item.reason}</p></td>
          <td>{[item.unit, item.scale && item.scale !== "1" ? item.scale : null].filter(Boolean).join(" · ")}</td>
          <td><Chip tone={MATCH_TONE[matchingState(item, inQuestion.has(key))]}>{matchingState(item, inQuestion.has(key))}</Chip></td>
        </tr>)}
      </Table>
      <p className="mt-3 break-words type-small text-text-2">Columns of the file that are not used: {mapping.unused.join(", ") || "none"}</p>
      {Object.entries(mapping.fields).filter(([, item]) => Object.keys(item.codes).length || Object.keys(item.exclude).length).length > 0 &&
        <details className="mt-3">
          <summary>Recorded code decisions</summary>
          <Table headings={["AVK input", "Source code", "Decision"]}>
            {Object.entries(mapping.fields).flatMap(([field, item]) => [
              ...Object.entries(item.codes).map(([code, value]) => <tr key={field + code}><td title={variableHint(field)}>{readable(field)}</td><td>{code}</td><td>{value}</td></tr>),
              ...Object.entries(item.exclude).map(([code, reason]) => <tr key={field + code}><td title={variableHint(field)}>{readable(field)}</td><td>{code}</td><td>Left out: {reason}</td></tr>),
            ])}
          </Table>
        </details>}
    </Card>
    {session.written ? <p className="text-text-2">The matching was confirmed by {mapping.confirmed_by}.</p> : <form className="space-y-4"
      onSubmit={(event) => { event.preventDefault(); setAnswering(undefined); confirm(by, name); }}>
      <Card title="Save the column matching">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name for this matching"><Input value={name} onChange={(event) => setName(event.target.value)} /></Field>
          <Field label="Confirmed by"><Input value={by} onChange={(event) => setBy(event.target.value)} /></Field>
        </div>
        <p className="mt-3 type-small text-text-2">This confirms the column matching only. Data, assumptions and results have their own checks.</p>
      </Card>
      {!answering && <Problem error={error} />}
      <Button variant="primary" busy={busy} disabled={!!left || !name.trim() || !by.trim()}>Confirm column matching</Button>
    </form>}
  </div>;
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

function ReviewDetails({ session, preview }: { session: ImportSession; preview: Preview }) {
  return <>
    {(preview.rejections.length > 0 || preview.exclusions.length > 0) && <Card title="Rows outside the book">
      {preview.rejections.length > 0 && <>
        <Table headings={["Rejection reason", "Input", "Rows", "First data row"]} numeric={[2, 3]}>
          {preview.rejections.map((item, i) => <tr key={i}>
            <th scope="row">{item.rule}</th><td>{item.field}</td><td className="num">{number(item.rows)}</td><td className="num">{number(item.first_row)}</td>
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

function CheckStep({ session, product, run, save, advance, error, busy }: {
  session: ImportSession; product?: Product; run: Task; save: (data: ImportSession) => void;
  advance: () => void; error: unknown; busy: boolean;
}) {
  const [date, setDate] = useState(session.check?.valuation_date ?? "");
  const [controls, setControls] = useState<Record<string, string>>(
    Object.fromEntries((session.check?.controls ?? []).map((item) => [item.name, String(item.expected)])),
  );
  const [reason, setReason] = useState("");
  const figures = ["rows", ...(product?.fields.filter((item) => item.kind === "amount").map((item) => item.name) ?? [])];
  const check: Check = { valuation_date: date, controls: figures.filter((name) => controls[name]?.trim())
    .map((name) => ({ name, expected: Number(controls[name]), tolerance: 0 })) };
  const checked = !!session.check && JSON.stringify(session.check.controls) === JSON.stringify(check.controls)
    && session.check.valuation_date === date;
  const preview = session.written || checked ? session.preview : null;
  const checkedRows = preview ? checksTie(preview) : false;
  function submit(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      if (!preview) save(await onboarding.preview(session.id, check));
      else if (checkedRows) {
        save(await onboarding.write(session.id, check, reason));
        advance();
      }
    });
  }
  return <form onSubmit={submit} className="space-y-4">
    <Card title="Valuation date and source totals">
      <Field label="Valuation date" className="max-w-56">
        <Input type="date" value={date} onChange={(event) => setDate(event.target.value)} required disabled={!!session.written} />
      </Field>
      <details className="mt-4" open={session.written ? undefined : !!session.check?.controls.length || undefined}>
        <summary>Source system control totals (optional)</summary>
        <p className="my-2 type-small text-text-2">Enter totals in the units used in your extract. Row count excludes blank rows.</p>
        <div className="grid gap-3 sm:grid-cols-2">
          {figures.map((item) => <Field key={item} label={item === "rows" ? "Row count" : item}>
            <Input type="number" step={item === "rows" ? 1 : "any"} min={item === "rows" ? 0 : undefined}
              className="text-right tabular-nums" value={controls[item] ?? ""} disabled={!!session.written}
              onChange={(event) => setControls({ ...controls, [item]: event.target.value })} />
          </Field>)}
        </div>
      </details>
    </Card>
    {preview && <>
      <Reconciliation preview={preview} />
      <ReviewDetails session={session} preview={preview} />
      {!checkedRows && <Notice tone="error">Review the findings and correct any totals that do not tie before writing the book.</Notice>}
      {preview.rows.rejected > 0 && !session.written && <Field label="Why can valuation go ahead without the rejected rows?">
        <textarea className={inputClass + " min-h-18 py-2"} value={reason} onChange={(event) => setReason(event.target.value)} required />
      </Field>}
    </>}
    <Problem error={error} />
    {!session.written && <Button variant="primary" busy={busy} disabled={!date || (preview != null &&
      (!checkedRows || (preview.rows.rejected > 0 && !reason.trim())))}>
      {preview ? "Write the policy book" : "Check the book"}
    </Button>}
  </form>;
}

function BasisChecklist({ items }: { items: BasisItem[] }) {
  return <ul className="space-y-2">
    {items.map((item) => <li key={item.name} className="rounded-md border p-3">
      <p className="font-medium">{item.name}{item.origin === "demonstration" && <Chip tone="warn" className="ml-2">Demonstration</Chip>}
        {item.present === false && <Chip tone="bad" className="ml-2">File missing</Chip>}</p>
      <p className="break-words type-small text-text-2">{item.meaning}</p>
      {item.file && <p className="identifier break-all">{item.file}</p>}
    </li>)}
  </ul>;
}

function UseStep({ session, run, error, busy }: { session: ImportSession; run: Task; error: unknown; busy: boolean }) {
  const [workspace, setWorkspace] = useState("");
  const [file, setFile] = useState("");
  const [accepted, accept] = useState(false);
  const workspaces = useWorkspaces();
  const files = useRunFiles(workspace || null);
  const cache = useQueryClient();
  const studio = useStudio();
  const product = session.mapping!.product;
  const basis = useQuery({ queryKey: ["import-basis", workspace, file, product],
    queryFn: () => onboarding.basis(workspace, file, product), enabled: !!workspace && !!file, retry: false });
  const items = basis.data?.items ?? [];
  const demonstration = items.some((item) => item.origin === "demonstration");
  const go = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      const linked = session.linked ?? await onboarding.use(session.id, workspace, file, accepted);
      localStorage.removeItem(sessionKey);
      void cache.invalidateQueries({ queryKey: ["workspaces"] });
      studio.setWorkspace(linked.workspace);
      studio.setRunFile(linked.run_file);
      navigate("setup");
    });
  };
  return <form onSubmit={go} className="space-y-4">
    <Card title="Policy book written">
      <dl className="space-y-2">
        <div><dt className="type-caption text-text-2">Policy file</dt><dd className="break-all">{session.written!.policy_file}</dd></div>
        <div><dt className="type-caption text-text-2">Fingerprint (SHA-256)</dt><dd className="font-mono text-[12px] break-all">{session.written!.fingerprint}</dd></div>
      </dl>
    </Card>
    {session.preview && <Reconciliation preview={session.preview} />}
    {!session.linked && <Card title="Choose the assumptions for the run" subtitle="A run file with assumptions for this product and the same valuation date">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Basis workspace">
          <Select value={workspace} disabled={workspaces.isLoading}
            onChange={(value) => { setWorkspace(value); setFile(""); accept(false); }}
            options={[["", "Choose a workspace"], ...(workspaces.data?.workspaces ?? [])
              .map((item): [string, string] => [item.id, item.name])]} />
        </Field>
        <Field label="Basis run file">
          <Select value={file} disabled={!workspace || files.isLoading}
            onChange={(value) => { setFile(value); accept(false); }}
            options={[["", "Choose a run file"], ...(files.data?.run_files ?? [])
              .map((item): [string, string] => [item.file, item.file])]} />
        </Field>
      </div>
      <div className="mt-3 space-y-3">
        {workspaces.isLoading && <Spinner label="Loading workspaces" />}
        {workspaces.error && <Unread what="The list of workspaces" error={workspaces.error} retry={workspaces.refetch} busy={workspaces.isFetching} />}
        {workspaces.data?.workspaces.length === 0 && <Notice>Link a folder with a basis run file from Workspaces, then return to this import. <a href="/" className="underline">Open Workspaces</a></Notice>}
        {workspace && files.isLoading && <Spinner label="Loading run files" />}
        {files.error && <Unread what="The run files" error={files.error} retry={files.refetch} busy={files.isFetching} />}
        {workspace && files.data?.run_files.length === 0 && <Notice>This workspace has no run files. Choose another workspace.</Notice>}
        {file && basis.isLoading && <Spinner label="Checking the basis" />}
        {basis.error && <Unread what="The basis" error={basis.error} retry={basis.refetch} busy={basis.isFetching} />}
        {basis.data && (items.length ? <BasisChecklist items={items} /> : <Notice>This run file has no assumptions for the product. Choose another one.</Notice>)}
        {demonstration && <label className="flex items-start gap-2 rounded-md border border-warn/30 bg-warn-soft p-3">
          <input type="checkbox" className="mt-1 accent-accent" checked={accepted} onChange={(event) => accept(event.target.checked)} />
          I understand these are invented demonstration assumptions
        </label>}
      </div>
    </Card>}
    <Problem error={error} />
    <Button variant="primary" busy={busy} disabled={!session.linked &&
      (!workspace || !file || basis.isFetching || !!basis.error || !items.length || (demonstration && !accepted))}>
      {session.linked ? "Open Run setup" : "Create the run"}
    </Button>
  </form>;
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
    <PageHeader title="Import policies" subtitle="Match an extract to AVK, reconcile the book and prepare a run file."
      actions={(current || view === "unread") && <Button type="button" onClick={() => void askReset()} disabled={busy}>Start again</Button>} />
    {gone && !session && <Notice>The last import is no longer here. Start with a file.</Notice>}
    <Stepper session={current} current={step} open={open} busy={busy || view !== "open"} />
    {view === "reopening" ? <Spinner label="Reopening the last import" /> : view === "unread"
      ? <><Unread what="The last import" error={previous.error} retry={previous.refetch} busy={previous.isFetching} /><Problem error={error} /></>
      : <>
        {catalog.error && <Unread what="The list of products" error={catalog.error} retry={catalog.refetch} busy={catalog.isFetching} />}
        {catalog.data && !products.length && <Notice>No products are available for file import.</Notice>}
        <h2 ref={heading} tabIndex={-1} className="sr-only">Step {step + 1} of 4 · {steps[step]}</h2>
        <fieldset disabled={busy} aria-busy={busy} className="min-w-0">
          {step === 0 && <FileStep key={resetKey} session={current} save={save} advance={() => open(1)}
            run={run} error={error} busy={busy} products={catalog.data?.products} unavailable={catalog.data?.unavailable ?? []} />}
          {step === 1 && current?.mapping && <ColumnsStep session={current} product={product} busy={busy}
            error={error} answer={(answers) => run(async () => save(await onboarding.answer(current.id, answers)))}
            confirm={(by, name) => void run(async () => {
              save(await onboarding.confirm(current.id, by, name));
              void cache.invalidateQueries({ queryKey: ["import-mappings", current.mapping!.product] });
              open(2);
            })} />}
          {step === 2 && current && <CheckStep session={current} product={product} error={error} busy={busy}
            run={run} save={save} advance={() => open(3)} />}
          {step === 3 && current?.written && <UseStep session={current} run={run} error={error} busy={busy} />}
        </fieldset>
      </>}
  </div>;
}
