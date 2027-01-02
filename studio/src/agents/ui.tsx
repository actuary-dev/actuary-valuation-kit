/** The studio's components, as the agent screens call them, and the few that only those need. */
import * as Tooltip from "@radix-ui/react-tooltip";
import { Download, Inbox, RotateCw, Unplug, type LucideIcon } from "lucide-react";
import { Fragment, type ComponentProps, type ReactNode, type SelectHTMLAttributes } from "react";
import { fieldName, fieldText, inside, variableHint } from "@/agents/lib/names";
import { useOnline } from "@/agents/provider";
import { Button as StudioButton, Dialog, Empty as StudioEmpty, inputClass, Notice as StudioNotice, Spinner, StatusChip } from "@/components/ui";
import { cn, download } from "@/lib/format";

export { Chip, Field, PageHeader } from "@/components/ui";

export const Button = (props: ComponentProps<typeof StudioButton>) => <StudioButton type="button" {...props} />;
export const Status = ({ value }: { value: string }) => <StatusChip status={value} />;
export const Panel = ({ children, className }: { children: ReactNode; className?: string }) =>
  <section className={cn("min-w-0 rounded-xl border border-border bg-surface shadow-[var(--shadow-1)]", className)}>{children}</section>;
export const Empty = ({ title, children, icon: Icon = Inbox, action }: { title: string; children?: ReactNode; icon?: LucideIcon; action?: ReactNode }) =>
  <StudioEmpty title={title} icon={<Icon size={28} aria-hidden="true" />} action={action}>{children}</StudioEmpty>;
export const input = inputClass;
export const area = cn(inputClass, "h-auto resize-y py-2");
export const link = "type-small inline-flex items-center gap-1 font-medium text-accent-text underline-offset-2 hover:underline";

export function ErrorMessage({ error, retry }: { error: unknown; retry?: () => void }) {
  if (!error) return null;
  return <div role="alert"><Notice tone="error"><span>{error instanceof Error ? error.message : String(error)}</span>
    {retry && <Button size="sm" icon={<RotateCw size={13} />} onClick={retry}>Try again</Button>}</Notice></div>;
}
/** A request the reader started, such as recording a decision. */
export const Working = ({ children }: { children: string }) => <Spinner label={children} />;
/** A query that has no data yet. Queries wait while the service is out of reach. */
export const Waiting = ({ children = "Loading" }: { children?: string }) => useOnline() ? <Spinner label={children} /> :
  <p className="type-small flex items-center gap-2 p-4 text-text-2"><Unplug size={15} aria-hidden="true" />Waiting for the studio to answer again.</p>;
export const Notice = ({ children, tone = "warn" }: { children: ReactNode; tone?: ComponentProps<typeof StudioNotice>["tone"] }) =>
  <StudioNotice tone={tone} className="flex flex-wrap items-center gap-2 [&>svg]:shrink-0 [&>:is(span,div)]:min-w-0 [&>:is(span,div)]:flex-1">{children}</StudioNotice>;
export const Select = ({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement>) => <select className={cn(inputClass, props.multiple && "h-auto", className)} {...props} />;
export function Table({ children, label }: { children: ReactNode; label: string }) {
  return <div className="scroll-thin max-h-[74dvh] overflow-auto rounded-lg border border-border" tabIndex={0} role="region" aria-label={label}>
    <table className="grid-table w-full">{children}</table></div>;
}
/** Named facts. Those without a value are left out. */
export function Details({ fields }: { fields: ReadonlyArray<readonly [string, ReactNode]> }) {
  return <dl className="details">{fields.filter(([, value]) => value != null && value !== "").map(([name, value]) =>
    <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>;
}
export function DataBlock({ value }: { value: unknown }) {
  if (value == null) return null;
  return <pre className="data-block" tabIndex={0}>{typeof value === "string" ? value : JSON.stringify(value, null, 2)}</pre>;
}

const empty = (value: unknown) => value == null || value === "" || (typeof value === "object" && Object.keys(value).length === 0);
const grouped = (value: unknown) => typeof value === "object" && value !== null && (!Array.isArray(value) || value.some((entry) => entry !== null && typeof entry === "object"));

/** A recorded value in words. Identifiers and digests stay as written. */
function FieldValue({ name, value }: { name: string; value: unknown }): ReactNode {
  if (Array.isArray(value)) {
    if (value.every((entry) => entry === null || typeof entry !== "object"))
      return value.map((entry, i) => <Fragment key={i}>{i > 0 && ", "}<FieldValue name={name} value={entry} /></Fragment>);
    return <ol className="grid list-decimal gap-1.5 pl-5">{value.map((entry, i) => <li key={i}><FieldValue name={name} value={entry} /></li>)}</ol>;
  }
  if (value && typeof value === "object") return <Fields value={value as Record<string, unknown>} />;
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value !== "string") return String(value);
  if (/(^|_)(ids?|sha256)$/.test(name) || /^[a-z]+_[0-9a-f]{8,}$/.test(value)) return <code>{value}</code>;
  return <span title={value}>{fieldText(name, value)}</span>;
}
function Fields({ value }: { value: Record<string, unknown> }) {
  const entries = Object.entries(value);
  const unset = entries.filter(([, item]) => empty(item)).map(([name]) => name);
  return <div className="field-list">
    <dl className="details">{entries.filter(([, item]) => !empty(item)).map(([name, item]) =>
      <div key={name} className={grouped(item) ? "field-group" : undefined}><dt title={variableHint(name)}>{fieldName(name)}</dt><dd><FieldValue name={name} value={item} /></dd></div>)}</dl>
    {unset.length > 0 && <p className="muted" title={unset.map(variableHint).join("\n")}>
      Not set: {unset.map((name, i) => i ? inside(fieldName(name)) : fieldName(name)).join(", ")}</p>}
  </div>;
}
/** A recorded object as named fields, with the record itself one click away. */
export function FieldBlock({ value }: { value: unknown }) {
  if (value == null) return null;
  if (typeof value !== "object") return <DataBlock value={value} />;
  return <div className="field-block">
    <FieldValue name="" value={value} />
    <details><summary>As recorded</summary><DataBlock value={value} /></details>
  </div>;
}

/** What a pointer or the focus brings up. `onOpenChange` lets a hint fetch what it says. */
export function Hint({ children, text, onOpenChange }: { children: ReactNode; text: ReactNode; onOpenChange?: (open: boolean) => void }) {
  return <Tooltip.Root onOpenChange={onOpenChange}><Tooltip.Trigger asChild>{children}</Tooltip.Trigger>
    <Tooltip.Portal><Tooltip.Content sideOffset={6} collisionPadding={12} className="type-small z-50 max-w-sm rounded-md bg-text px-3 py-2 break-words text-surface shadow-[var(--shadow-2)]">{text}</Tooltip.Content></Tooltip.Portal>
  </Tooltip.Root>;
}
export function Drawer({ title, description, open, onClose, children }: { title: string; description: string; open: boolean; onClose: () => void; children: ReactNode }) {
  return <Dialog wide open={open} onOpenChange={(next) => !next && onClose()} title={title} description={description}><div className="agents stack">{children}</div></Dialog>;
}
export function JsonExport({ filename, label, value, disabled }: { filename: string; label: string; value: () => unknown; disabled?: boolean }) {
  return <Button size="sm" className="self-start" icon={<Download size={14} />} disabled={disabled} onClick={() => download(filename, `${JSON.stringify(value(), null, 2)}\n`, "application/json")}>Export {label}</Button>;
}
