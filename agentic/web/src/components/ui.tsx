import * as Dialog from "@radix-ui/react-dialog";
import * as Tooltip from "@radix-ui/react-tooltip";
import { AlertCircle, Inbox, LoaderCircle, RotateCw, Unplug, X, type LucideIcon } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";
import { useOnline } from "@/api/provider";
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
