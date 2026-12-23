import * as Dialog from "@radix-ui/react-dialog";
import * as Tooltip from "@radix-ui/react-tooltip";
import { AlertCircle, Inbox, LoaderCircle, RotateCw, Unplug, X, type LucideIcon } from "lucide-react";
import { Fragment, type ButtonHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from "react";
import { useOnline } from "@/api/provider";
import { fieldName, fieldText, inside, variableHint } from "@/lib/names";
import { statusMeta } from "@/lib/status";

export function Button({ children, tone = "plain", className = "", ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { tone?: "plain" | "primary" | "ghost" | "danger" }) {
  return <button type="button" {...props} className={`button ${tone} ${className}`}>{children}</button>;
}
export function Chip({ children, tone = "neutral" }: { children: ReactNode; tone?: string }) {
  return <span className={`chip ${tone}`}>{children}</span>;
}
/** The one way to show a state: the same word, colour and icon on every screen. */
export function Status({ value }: { value: string }) {
  const { label, tone, icon: Icon, busy } = statusMeta(value);
  return <Chip tone={tone}><Icon size={12} aria-hidden="true" className={busy ? "busy" : undefined} />{label}</Chip>;
}
export function PageTitle({ title, children }: { title: string; children?: ReactNode }) {
  return <header className="page-title"><h1>{title}</h1>{children && <p>{children}</p>}</header>;
}
export function Panel({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`panel ${className}`}>{children}</section>;
}
export function Empty({ title, children, icon: Icon = Inbox }: { title: string; children?: ReactNode; icon?: LucideIcon }) {
  return <div className="empty"><span className="empty-icon"><Icon size={20} aria-hidden="true" /></span><h3>{title}</h3>{children && <div>{children}</div>}</div>;
}
export function ErrorMessage({ error, retry }: { error: unknown; retry?: () => void }) {
  if (!error) return null;
  return <div role="alert" className="notice negative"><AlertCircle size={16} aria-hidden="true" />
    <span>{error instanceof Error ? error.message : String(error)}</span>
    {retry && <Button className="notice-action" onClick={retry}><RotateCw size={14} aria-hidden="true" />Try again</Button>}</div>;
}
/** A request the reader started, such as recording a decision. */
export function Working({ children }: { children: ReactNode }) {
  return <p className="waiting" role="status"><LoaderCircle size={15} aria-hidden="true" className="busy" />{children}</p>;
}
/** A query that has no data yet. Queries wait while the service is out of reach. */
export function Waiting({ children = "Loading…" }: { children?: ReactNode }) {
  return useOnline() ? <Working>{children}</Working> :
    <p className="waiting"><Unplug size={15} aria-hidden="true" />Waiting for the service to reconnect.</p>;
}
export function Notice({ children, tone = "warning" }: { children: ReactNode; tone?: string }) {
  return <div className={`notice ${tone}`}>{children}</div>;
}
export function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="field"><span>{label}</span>{children}</label>;
}
export function Select({ children, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className="input" {...props}>{children}</select>;
}
export function Table({ children, label }: { children: ReactNode; label: string }) {
  return <div className="table-scroll" tabIndex={0} role="region" aria-label={label}>
    <table className="grid-table">{children}</table>
  </div>;
}
export function Details({ fields }: { fields: ReadonlyArray<readonly [string, ReactNode]> }) {
  return <dl className="details">{fields.filter(([, value]) => value != null && value !== "").map(([name, value]) =>
    <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>;
}
export function DataBlock({ value }: { value: unknown }) {
  if (value == null) return null;
  return <pre className="data-block" tabIndex={0}>{typeof value === "string" ? value : JSON.stringify(value, null, 2)}</pre>;
}
const empty = (value: unknown) => value == null || value === ""
  || typeof value === "object" && Object.keys(value).length === 0;

const grouped = (value: unknown) => typeof value === "object" && value !== null
  && (!Array.isArray(value) || value.some((entry) => entry !== null && typeof entry === "object"));

/** A recorded value in words. Identifiers and digests stay as written. */
function FieldValue({ name, value }: { name: string; value: unknown }): ReactNode {
  if (Array.isArray(value)) {
    if (value.every((entry) => entry === null || typeof entry !== "object"))
      return value.map((entry, i) => <Fragment key={i}>{i > 0 && ", "}<FieldValue name={name} value={entry} /></Fragment>);
    return <ol className="field-items">{value.map((entry, i) => <li key={i}><FieldValue name={name} value={entry} /></li>)}</ol>;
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
export function Hint({ children, text, onOpenChange }: {
  children: ReactNode; text: ReactNode; onOpenChange?: (open: boolean) => void;
}) {
  return <Tooltip.Root onOpenChange={onOpenChange}><Tooltip.Trigger asChild>{children}</Tooltip.Trigger>
    <Tooltip.Portal><Tooltip.Content className="hint" sideOffset={7} collisionPadding={12}>
      {text}<Tooltip.Arrow className="hint-arrow" />
    </Tooltip.Content></Tooltip.Portal>
  </Tooltip.Root>;
}
export function Drawer({ title, description, open, onClose, children, modal = false }: {
  title: string; description: string; open: boolean; onClose: () => void; children: ReactNode; modal?: boolean;
}) {
  return <Dialog.Root open={open} onOpenChange={(next) => { if (!next) onClose(); }}>
    <Dialog.Portal>
      <Dialog.Overlay className="dialog-shade" />
      <Dialog.Content className={`dialog-content ${modal ? "dialog-center" : ""}`}
        onCloseAutoFocus={(event) => {
          const trigger = document.querySelector<HTMLElement>("[data-drawer-trigger='active']");
          if (trigger) {
            event.preventDefault();
            trigger.removeAttribute("data-drawer-trigger");
            trigger.focus();
          }
        }}>
        <header className="drawer-heading">
          <div><Dialog.Title>{title}</Dialog.Title><Dialog.Description>{description}</Dialog.Description></div>
          <Dialog.Close asChild><Button tone="ghost" aria-label="Close"><X size={20} /></Button></Dialog.Close>
        </header>
        <div className="drawer-body">{children}</div>
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>;
}
export function preserveFocus(element: HTMLElement) {
  element.dataset.drawerTrigger = "active";
}
