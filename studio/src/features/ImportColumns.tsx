import { useEffect, useRef, useState, type FormEvent } from "react";
import type { FieldMapping, ImportSession, PolicyField, Product, Question } from "@/api/onboarding";
import { Button, Card, Chip, Field, Input, Notice, Select } from "@/components/ui";
import { cn } from "@/lib/format";
import { inside, readable, variableHint } from "@/lib/labels";

/** What the person chose, as text, by question and, for codes, by code. */
export type Picks = Record<string, string>;
export type Changes = Record<string, unknown>;
export type Answers = { field: string; changes: Changes }[];

const CURRENCIES = ["USD", "EUR", "GBP", "INR", "JPY", "CHF", "AUD", "CAD", "SGD", "HKD"];
const ABSENT = "-";
const FIXED = "=";
const NAME = "avk-studio-name";
const keyOf = (q: Question, part = "") => `${q.field}/${q.kind}/${part}`;
const text = (value: unknown) => (Array.isArray(value) ? JSON.stringify(value) : String(value));
const NUMBER_FORMATS: [string, string][] = [["plain", "1234.56"], ["comma_thousands", "1,234.56"], ["indian", "1,23,456.78"], ["decimal_comma", "1.234,56"]];

/** Accepted AVK values without a second spelling of the same meaning. */
export function distinctValues(values: Record<string, string>) {
  return Object.entries(values).filter(([, label], i, all) => all.findIndex((other) => other[1] === label) === i);
}

/** The value a code of the file most likely means, in the spelling the list offers, or "". */
function meant(field: PolicyField | undefined, suggested: unknown): string {
  if (suggested == null) return "";
  const targets = distinctValues(field?.values ?? {});
  return (targets.find(([value]) => value === String(suggested)) ?? targets.find(([, label]) => label === field?.values[String(suggested)]))?.[0] ?? String(suggested);
}

/** What a question starts on: the program's suggestion, or the only answer there is. */
function start(q: Question): string {
  if (q.suggested != null) return text(q.suggested);
  return q.options.length === 1 ? text(q.options[0].value) : "";
}

/** The factor of a premium paid once a year is 1: that payment is the yearly premium. */
const factorOf = (picks: Picks, q: Question, times: string) => picks[keyOf(q, times)] ?? (times === "1" ? "1" : "");

/** The changes that settle one question about a column, or null while something is not chosen. */
export function settle(q: Question, item: FieldMapping, field: PolicyField | undefined, picks: Picks, columns: string[]): Changes | null {
  const pick = (part = "") => (picks[keyOf(q, part)] ?? "").trim();
  if (item.source == null && item.constant == null) return null;
  if (item.source != null && !columns.includes(item.source)) return null;
  const chosen = pick() || start(q);
  switch (q.kind) {
    case "unit": case "scale": case "number_format":
      return chosen ? { [q.kind]: chosen, confirmed: true } : null;
    case "column": // the column has cells that are not numbers as they stand
      return item.number_format ? { confirmed: true } : pick("format") ? { number_format: pick("format"), confirmed: true } : null;
    case "date_format": {
      if (!chosen) return null;
      const formats = chosen.startsWith("[") ? (JSON.parse(chosen) as string[]) : [chosen];
      const short = formats.some((format) => format.includes("%y"));
      const pivot = Number(pick("pivot"));
      if (short && !(Number.isInteger(pivot) && pivot >= 1 && pivot <= 9900)) return null;
      return { date_formats: formats, century_pivot: short ? pivot : null, confirmed: true };
    }
    case "codes": {
      const codes = { ...item.codes }, exclude = { ...item.exclude };
      for (const option of q.options) {
        const code = String(option.value);
        const value = pick(code) || meant(field, option.suggested);
        if (value === "exclude") {
          if (!pick(code + "/why")) return null;
          exclude[code] = pick(code + "/why");
        } else if (value) codes[code] = value;
        else return null;
      }
      return { codes, exclude, confirmed: true };
    }
    case "modal_factors": {
      const found = q.options.map((option): [string, number] => [String(option.value), Number(factorOf(picks, q, String(option.value)))]);
      return found.length && found.every(([, factor]) => factor > 0) ? { modal_factors: { ...item.modal_factors, ...Object.fromEntries(found) }, confirmed: true } : null;
    }
    default:
      return { confirmed: true };
  }
}

/** Every open question settled together, and the inputs that still need a choice. */
export function settled(session: ImportSession, fields: PolicyField[], picks: Picks): { answers: Answers; missing: string[] } {
  const answers = new Map<string, Changes>();
  const missing = new Set<string>();
  for (const q of session.questions ?? []) {
    if (q.field === "unused") answers.set(q.field, { confirmed: true });
    else {
      const changes = settle(q, session.mapping!.fields[q.field], fields.find((f) => f.name === q.field), picks, session.source?.columns ?? []);
      if (changes) answers.set(q.field, { ...answers.get(q.field), ...changes });
      else missing.add(q.field);
    }
  }
  return { answers: [...answers].filter(([field]) => !missing.has(field)).map(([field, changes]) => ({ field, changes })), missing: [...missing] };
}

const LABEL: Partial<Record<Question["kind"], string>> = { scale: "Amounts are in", number_format: "Numbers look like", date_format: "Dates look like" };
const plainDate = (label: string) => label.replace(/ \([^)]*%[^)]*\)$/, "");

/** How the cells of a column are to be read: only what the file does not show by itself. */
function Reading({ q, item, field, picks, put }: { q: Question; item: FieldMapping; field?: PolicyField; picks: Picks; put: (key: string, value: string) => void }) {
  const at = (part = "") => picks[keyOf(q, part)] ?? "";
  const value = at() || start(q);
  const name = inside(readable(q.field));
  if (q.kind === "identifier") return <p className="text-text-2">{q.reason}</p>;
  if (q.kind === "unit" || q.kind === "scale" || q.kind === "number_format" || q.kind === "date_format") {
    const label = LABEL[q.kind] ?? (q.field.includes("Premium") && q.options.some((o) => o.value === "annual") ? "The premium is for" : "Given as");
    const options = q.options.map((o): [string, string] => [text(o.value), q.kind === "date_format" ? plainDate(o.label) : NUMBER_FORMATS.find(([key]) => key === o.value)?.[1] ?? o.label]);
    return <>
      <Field label={label}>
        <Select label={`${label}: ${name}`} value={value} onChange={(next) => put(keyOf(q), next)} options={[["", "Choose"], ...options]} />
      </Field>
      {!value && q.kind === "date_format" && <p className="type-caption font-normal text-text-2">{q.reason}</p>}
      {q.kind === "date_format" && value.includes("%y") && <Field label="Two-digit years start at" hint="With 1950, 49 is 2049 and 50 is 1950">
        <Input inputMode="numeric" value={at("pivot")} onChange={(event) => put(keyOf(q, "pivot"), event.target.value)} aria-label={`Two-digit years start at: ${name}`} />
      </Field>}
    </>;
  }
  if (q.kind === "column" && item.source != null) return <>
    <p className="text-warn">{q.reason}</p>
    {!item.number_format && <Field label="Numbers look like">
      <Select label={`Numbers look like: ${name}`} value={at("format")} onChange={(next) => put(keyOf(q, "format"), next)} options={[["", "Choose"], ...NUMBER_FORMATS]} />
    </Field>}
  </>;
  if (q.kind === "modal_factors") return q.options.length ? <>{q.options.map((o) => <Field key={String(o.value)} label={String(o.value) === "1" ? "One payment a year, as a part of the yearly premium" : `One of ${o.value} payments a year, as a part of the yearly premium`}
    hint={String(o.value) === "1" ? "1 means the whole yearly premium" : `Without a surcharge for paying in parts: ${(1 / Number(o.value)).toFixed(4)}`}>
    <Input inputMode="decimal" value={factorOf(picks, q, String(o.value))} onChange={(event) => put(keyOf(q, String(o.value)), event.target.value)} aria-label={`Premium factor for ${o.value} payments a year`} />
  </Field>)}</> : <p className="text-text-2">Settle the premium frequency first.</p>;
  if (q.kind !== "codes") return null;
  const targets = distinctValues(field?.values ?? {});
  return <>
    {!targets.length && <p className="type-caption font-normal text-text-2">Enter the values your assumption tables use.</p>}
    {q.options.map((o) => {
      const code = String(o.value);
      const chosen = at(code) || meant(field, o.suggested);
      return <div key={code} className="flex flex-wrap items-center gap-2">
        <span className="min-w-10 font-medium" title={o.evidence}>{code}</span>
        {targets.length ? <Select className="w-auto min-w-36 flex-1" label={`${code} in ${name} means`} value={chosen} onChange={(next) => put(keyOf(q, code), next)}
          options={[["", "Choose"], ...targets.map(([key, label]): [string, string] => [key, label]), ["exclude", "Leave these rows out"]]} />
          : <Input className="w-auto min-w-36 flex-1" aria-label={`${code} in ${name} means`} value={chosen} onChange={(event) => put(keyOf(q, code), event.target.value)} />}
        {chosen === "exclude" && <Input className="min-w-36" aria-label={`Why rows with ${code} are left out`} placeholder="Why, for example lapsed" value={at(code + "/why")} onChange={(event) => put(keyOf(q, code + "/why"), event.target.value)} />}
      </div>;
    })}
  </>;
}

/** A stored number such as 311.03999999999996 as the person knows it. */
const short = (value: string) => (/^-?\d+\.\d{7,}$|^-?\d+\.0$/.test(value) ? String(Number(Number(value).toPrecision(12))) : value);

/** How the column was read, once that is settled. */
function read(item: FieldMapping, field?: PolicyField): string {
  const codes = Object.entries(item.codes).map(([code, value]) => [code, String(field?.values[String(value)] ?? value)])
    .filter(([code, label]) => code !== label).map(([code, label]) => `${code}: ${label}`);
  return [...codes, ...Object.entries(item.exclude).map(([code, why]) => `${code}: left out, ${why}`), item.unit && readable(item.unit), item.scale && item.scale !== "1" && readable(item.scale)].filter(Boolean).join(" · ");
}

function Row({ field, item, questions, picks, put, change, session, open }: {
  field: PolicyField; item: FieldMapping; questions: Question[]; picks: Picks; put: (key: string, value: string) => void;
  change: (changes: Changes, step: number) => void; session: ImportSession; open: boolean;
}) {
  const { columns = [], samples = {} } = session.source ?? {};
  const [typing, setTyping] = useState<string>();
  // An arrow key picks every option it passes. The one it stops at counts, on Enter or on leaving.
  const [held, setHeld] = useState<string>();
  const keys = useRef(false);
  const currency = field.name === "Currency";
  const known = currency ? CURRENCIES.map((code): [string, string] => [code, code]) : distinctValues(field.values);
  const needed = field.required || currency;
  const absent = item.source == null && item.constant == null;
  const lost = item.source != null && !columns.includes(item.source);
  const fits = questions.find((q) => ["column", "status", "currency"].includes(q.kind))?.options.map((o) => String(o.value)) ?? [];
  const others = columns.filter((column) => !fits.includes(column));
  const value = typing !== undefined ? FIXED : lost ? "" : item.source ?? (item.constant != null ? FIXED + item.constant : !needed && (item.absent || !open) ? ABSENT : "");
  const pick = (next: string, step = 0) => {
    setHeld(undefined);
    setTyping(next === FIXED ? "" : undefined);
    if (next === ABSENT) change({ source: null, constant: null, absent: true }, step);
    else if (next.startsWith(FIXED)) { if (next !== FIXED) change({ source: null, constant: next.slice(1), absent: false, confirmed: true }, step); }
    else if (next) change({ source: next, constant: null, absent: false, confirmed: false }, step);
  };
  return <tr data-open={open || undefined} className={cn(open && "bg-warn-soft/60")}>
    <th scope="row" className="min-w-44 !whitespace-normal align-top" title={variableHint(field.name)}>{readable(field.name)}
      <span className="mt-0.5 line-clamp-3 max-w-64 type-caption font-normal text-text-2" title={field.meaning}>{field.meaning}</span></th>
    <td className="min-w-44 align-top">
      <div onPointerDown={() => { keys.current = false; }}
        onKeyDown={(event) => {
          keys.current = true;
          if (event.key === "Enter" && held !== undefined) { event.preventDefault(); pick(held); }
        }}
        onBlur={(event) => {
          if (held === undefined) return;
          const to = event.relatedTarget;
          pick(held, !to ? 0 : event.currentTarget.compareDocumentPosition(to) & Node.DOCUMENT_POSITION_FOLLOWING ? 1 : -1);
        }}>
      <Select label={`Column for ${inside(readable(field.name))}`} value={held ?? value} onChange={(next) => (keys.current ? setHeld(next === value ? undefined : next) : pick(next))} disabled={!!session.written} options={[
        ["", lost ? `${item.source} is not in this file` : known.length ? "Choose a column or a value" : "Choose a column"],
        ...[...fits, ...others].map((column): [string, string] => [column, column]),
        ...(item.source && !lost && !columns.includes(item.source) ? [[item.source, item.source] as [string, string]] : []),
        ...known.map(([key, label]): [string, string] => [FIXED + key, `Every policy: ${label}`]),
        ...(item.constant != null && !known.some(([key]) => key === String(item.constant)) ? [[FIXED + item.constant, `Every policy: ${item.constant}`] as [string, string]] : []),
        ...((currency || !known.length) && field.kind !== "identifier" ? [[FIXED, currency ? "Another currency" : "The same value for every policy"] as [string, string]] : []),
        ...(needed ? [] : [[ABSENT, "Not in my file"] as [string, string]]),
      ]} />
      </div>
      {typing !== undefined && <div className="mt-2 flex gap-2">
        <Input autoFocus aria-label={`Value of ${inside(readable(field.name))} for every policy`} placeholder={currency ? "Three letters" : "Value"} value={typing}
          onChange={(event) => setTyping(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); if (typing.trim()) pick(FIXED + typing.trim()); } }} />
        <Button type="button" className="h-9" disabled={!typing.trim()} onClick={() => pick(FIXED + typing.trim())}>Set</Button>
      </div>}
      {open && absent && typing === undefined && <p className="mt-1.5 type-caption font-normal whitespace-normal text-text-2">{needed ? "No column was matched. Choose the one that holds it, or give one value for every policy." : `If your file has none, choose “Not in my file”. ${field.note}`}</p>}
      {item.match === "likely" && !item.confirmed && <Chip tone="warn" className="mt-1.5" title={item.reason}>A guess: please check</Chip>}
    </td>
    <td className="max-w-40 align-top !whitespace-normal text-text-2">{item.source && !lost ? [...new Set((samples[item.source] ?? []).map(short))].join(", ") : absent ? "" : "The same for every policy"}</td>
    <td className="min-w-44 align-top !whitespace-normal"><div className="flex flex-col gap-2">
      {!lost && questions.map((q) => <Reading key={q.kind} q={q} item={item} field={field} picks={picks} put={put} />)}
      {!questions.length && <span className="text-text-2">{read(item, field)}</span>}
    </div></td>
  </tr>;
}

/** One table for the whole file: a column for each input, how to read it, and one button for all. */
export function ColumnsStep({ session, product, change, accept, error, busy, named }: {
  /** The name to save the matching under, when the person need not give one. */ named?: string;
  session: ImportSession; product: Product; change: (answers: Answers) => Promise<void>;
  accept: (answers: Answers, by: string, name: string) => Promise<void>; error: unknown; busy: boolean;
}) {
  const mapping = session.mapping!;
  const questions = session.questions ?? [];
  const [picks, setPicks] = useState<Picks>({});
  const [name, setName] = useState(named ?? (session.confirmed || session.written ? mapping.name : session.name.replace(/\.[^.]+$/, "").replace(/_+/g, " ") || mapping.name)); // this month's file, not last month's
  const [by, setBy] = useState(mapping.confirmed_by ?? localStorage.getItem(NAME) ?? "");
  const [pressed, setPressed] = useState(false);
  const table = useRef<HTMLDivElement>(null);
  const back = useRef<{ label: string; step: number } | null>(null);
  const { answers, missing } = settled(session, product.fields, picks);
  const asked = new Set(questions.map((q) => q.field));
  const used = (field: PolicyField) => asked.has(field.name) || mapping.fields[field.name]?.source != null || mapping.fields[field.name]?.constant != null;
  const rows = product.fields.filter((field) => mapping.fields[field.name]);
  // A change of column goes to the program first, which locks the form: then the focus goes on from the list.
  useEffect(() => {
    if (busy || !back.current) return;
    const { label, step } = back.current;
    const controls = [...(table.current?.querySelectorAll<HTMLElement>("select, input") ?? [])].filter((control) => !control.closest("details:not([open])"));
    const at = controls.findIndex((control) => control.getAttribute("aria-label") === label);
    (controls[at + step] ?? controls[at])?.focus();
    back.current = null;
  }, [busy, session]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setPressed(true);
    if (missing.length) {
      [...(table.current?.querySelectorAll<HTMLInputElement | HTMLSelectElement>("tr[data-open] select, tr[data-open] input") ?? [])]
        .find((control) => !control.value)?.focus();
      return;
    }
    localStorage.setItem(NAME, by.trim());
    void accept(answers, by.trim(), name.trim());
  };
  const row = (field: PolicyField) => <Row key={field.name} field={field} item={mapping.fields[field.name]} questions={questions.filter((q) => q.field === field.name)}
    picks={picks} put={(key, value) => setPicks((all) => ({ ...all, [key]: value }))} session={session} open={missing.includes(field.name)}
    change={(changes, step) => {
      back.current = { label: `Column for ${inside(readable(field.name))}`, step };
      setPicks((all) => Object.fromEntries(Object.entries(all).filter(([key]) => !key.startsWith(field.name + "/"))));
      void change([{ field: field.name, changes }]);
    }} />;
  const heads = <thead><tr>{["AVK needs", "Column in your file", "First values", "Read as"].map((head) => <th key={head} scope="col">{head}</th>)}</tr></thead>;
  const rest = rows.filter((field) => !used(field));
  return <form className="space-y-4" onSubmit={submit}>
    {session.reused && <Notice>The columns are matched as you did last time, in “{mapping.name}”.</Notice>}
    <Card padded={false} title="Is this how your file reads?" subtitle={missing.length
      ? `Check each line. ${missing.length === 1 ? "The marked line needs" : `The ${missing.length} marked lines need`} a choice from you.`
      : "Check each line. Change a column in its list if it is the wrong one."}>
      <div ref={table}>
        <div className="scroll-thin overflow-x-auto" tabIndex={0} role="region" aria-label="Columns of your file">
          <table className="grid-table w-full">{heads}<tbody>{rows.filter(used).map(row)}</tbody></table>
        </div>
        {rest.length > 0 && <details className="border-t border-border px-4 py-3"><summary>{rest.length} more {rest.length === 1 ? "input" : "inputs"} your file does not have, and need not</summary>
          <div className="mt-2 overflow-x-auto"><table className="grid-table w-full">{heads}<tbody>{rest.map(row)}</tbody></table></div></details>}
        {mapping.unused.length > 0 && <p className="border-t border-border px-4 py-3 break-words type-small text-text-2">Not used: {mapping.unused.join(", ")}</p>}
      </div>
    </Card>
    {session.written ? <p className="text-text-2">Confirmed by {mapping.confirmed_by}.</p> : <Card>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Your name" hint="Recorded as the person who checked the columns"><Input value={by} required autoComplete="name" onChange={(event) => setBy(event.target.value)} /></Field>
        {!named && <Field label="Name of the book" hint="Also used next time a file has these columns"><Input value={name} required onChange={(event) => setName(event.target.value)} /></Field>}
      </div>
      <div aria-live="polite">{pressed && missing.length > 0 && <Notice tone="warn" className="mt-3">Still to fill in: {missing.map((field) => inside(readable(field))).join(", ")}.</Notice>}
        {error !== undefined && <Notice tone="error" className="mt-3">{error instanceof Error ? error.message : "The columns could not be saved. Try again."}</Notice>}</div>
      <Button variant="primary" className="mt-4" busy={busy}>Use these columns</Button>
    </Card>}
  </form>;
}
