import * as Dialog from "@radix-ui/react-dialog";
import * as Tooltip from "@radix-ui/react-tooltip";
import { AlertCircle, Database, X } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";
import { titleCase } from "@/lib/format";

export function Button({ children, tone = "plain", className = "", ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { tone?: "plain" | "primary" | "ghost" | "danger" }) {
  return <button type="button" {...props} className={`button ${tone} ${className}`}>{children}</button>;
}
export function Chip({ children, tone = "neutral" }: { children: ReactNode; tone?: string }) {
  return <span className={`chip ${tone}`}>{children}</span>;
}
const statusTones: Record<string, string> = {
  pass: "positive", answered: "positive", completed: "positive", done: "positive",
  qualified: "warning", awaiting_human: "warning", awaiting_approval: "warning", compiling: "warning",
  fail: "negative", failed: "negative", refused: "negative", insufficient_evidence: "negative",
  running: "teal", connected: "teal", identical: "positive", within_tolerance: "positive", different: "warning",
};
export function Status({ value }: { value: string }) {
  return <Chip tone={statusTones[value]}>{titleCase(value)}</Chip>;
}
export function PageTitle({ title, children }: { title: string; children?: ReactNode }) {
  return <header className="page-title"><h1>{title}</h1>{children && <p>{children}</p>}</header>;
}
export function Panel({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`panel ${className}`}>{children}</section>;
}
export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><Database size={22} aria-hidden="true" /><h3>{title}</h3>{children && <div>{children}</div>}</div>;
}
export function ErrorMessage({ error }: { error: unknown }) {
  if (!error) return null;
  return <div role="alert" className="notice negative"><AlertCircle size={16} aria-hidden="true" />
    <span>{error instanceof Error ? error.message : String(error)}</span></div>;
}
export function Waiting({ children = "Loading…" }: { children?: ReactNode }) {
  return <p className="waiting" role="status">{children}</p>;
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
