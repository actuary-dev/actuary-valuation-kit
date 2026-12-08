import * as RadixDialog from "@radix-ui/react-dialog";
import * as Tooltip from "@radix-ui/react-tooltip";
import { Info, Loader2, X } from "lucide-react";
import { forwardRef, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode } from "react";
import { cn } from "@/lib/format";

type Variant = "primary" | "secondary" | "ghost" | "danger";

export const Button = forwardRef<
  HTMLButtonElement,
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md"; busy?: boolean; icon?: ReactNode }
>(function Button({ variant = "secondary", size = "md", busy, icon, className, children, disabled, ...rest }, ref) {
  return (
    <button
      ref={ref}
      disabled={disabled || busy}
      className={cn(
        "inline-flex shrink-0 items-center justify-center gap-1.5 rounded-md font-medium whitespace-nowrap transition-colors disabled:opacity-50",
        size === "sm" ? "h-7 px-2.5 text-[13px]" : "h-9 px-3.5",
        variant === "primary" && "bg-accent text-on-accent hover:brightness-110",
        variant === "secondary" && "border border-border bg-surface text-text hover:bg-surface-2",
        variant === "ghost" && "text-text-2 hover:bg-surface-2 hover:text-text",
        variant === "danger" && "border border-neg/40 bg-surface text-neg hover:bg-neg-soft",
        className,
      )}
      {...rest}
    >
      {busy ? <Loader2 size={14} className="animate-spin" /> : icon}
      {children}
    </button>
  );
});

export function Card({ title, actions, children, className, subtitle, padded = true }: { title?: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; padded?: boolean }) {
  return (
    <section className={cn("rounded-xl border border-border bg-surface shadow-[var(--shadow-1)]", className)}>
      {(title || actions) && (
        <header className="flex min-h-12 items-center gap-3 border-b border-border px-4 py-2">
          <div className="min-w-0 flex-1">
            {title && <h2 className="type-subhead truncate">{title}</h2>}
            {subtitle && <div className="type-caption font-normal text-text-2">{subtitle}</div>}
          </div>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={cn(padded && "p-4")}>{children}</div>
    </section>
  );
}

const STATUS: Record<string, string> = {
  completed: "bg-pos-soft text-pos",
  PASS: "bg-pos-soft text-pos",
  running: "bg-accent-soft text-accent-text",
  queued: "bg-surface-2 text-text-2",
  failed: "bg-neg-soft text-neg",
  FAIL: "bg-neg-soft text-neg",
  stopped: "bg-warn-soft text-warn",
  interrupted: "bg-warn-soft text-warn",
  edited: "bg-edit text-warn",
};

export function Chip({ status, children, className }: { status?: string; children: ReactNode; className?: string }) {
  return (
    <span className={cn("type-caption inline-flex h-6 items-center gap-1 rounded-full px-2.5 whitespace-nowrap", STATUS[status ?? ""] ?? "bg-surface-2 text-text-2", className)}>
      {status === "running" && <Loader2 size={12} className="animate-spin" />}
      {children}
    </span>
  );
}

export function Field({ label, hint, children, className }: { label: ReactNode; hint?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <label className={cn("flex flex-col gap-1", className)}>
      <span className="type-caption text-text-2">{label}</span>
      {children}
      {hint && <span className="type-caption font-normal text-text-3">{hint}</span>}
    </label>
  );
}

export const inputClass =
  "h-9 w-full rounded-md border border-border bg-surface px-2.5 text-[14px] placeholder:text-text-3 hover:border-border-strong focus:border-accent focus:outline-none disabled:opacity-60";

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement> & { edited?: boolean }>(function Input({ className, edited, ...rest }, ref) {
  return <input ref={ref} className={cn(inputClass, edited && "border-edit-border bg-edit", className)} {...rest} />;
});

/** A number input that keeps the typed text while editing and reports finite numbers. */
export function NumberInput({ value, onChange, edited, step, min, max, className, placeholder, disabled }: { value: number | null | undefined; onChange: (value: number | null) => void; edited?: boolean; step?: number | string; min?: number; max?: number; className?: string; placeholder?: string; disabled?: boolean }) {
  return (
    <Input
      type="number"
      step={step ?? "any"}
      min={min}
      max={max}
      value={value === null || value === undefined || Number.isNaN(value) ? "" : value}
      placeholder={placeholder}
      disabled={disabled}
      edited={edited}
      className={cn("text-right", className)}
      onChange={(event) => {
        const text = event.target.value;
        if (text === "") return onChange(null);
        const number = Number(text);
        if (Number.isFinite(number)) onChange(number);
      }}
    />
  );
}

export function Select({ value, onChange, options, className, edited, disabled }: { value: string; onChange: (value: string) => void; options: (string | [string, string])[]; className?: string; edited?: boolean; disabled?: boolean }) {
  return (
    <select value={value} disabled={disabled} onChange={(event) => onChange(event.target.value)} className={cn(inputClass, "pr-8", edited && "border-edit-border bg-edit", className)}>
      {options.map((option) => {
        const [key, label] = Array.isArray(option) ? option : [option, option];
        return (
          <option key={key} value={key}>
            {label}
          </option>
        );
      })}
    </select>
  );
}

export function Segmented<T extends string>({ value, onChange, options, className }: { value: T; onChange: (value: T) => void; options: [T, ReactNode][]; className?: string }) {
  return (
    <div className={cn("inline-flex rounded-lg bg-surface-2 p-0.5", className)} role="radiogroup">
      {options.map(([key, label]) => (
        <button
          key={key}
          type="button"
          role="radio"
          aria-checked={value === key}
          onClick={() => onChange(key)}
          className={cn("type-small h-8 rounded-md px-3 font-medium text-text-2", value === key && "bg-surface text-text shadow-[var(--shadow-1)]")}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

export function Toggle({ checked, onChange, label, disabled }: { checked: boolean; onChange: (value: boolean) => void; label?: ReactNode; disabled?: boolean }) {
  return (
    <label className={cn("inline-flex cursor-pointer items-center gap-2 select-none", disabled && "opacity-50")}>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cn("relative h-5 w-9 rounded-full transition-colors", checked ? "bg-accent" : "bg-border-strong/50")}
      >
        <span className={cn("absolute top-0.5 size-4 rounded-full bg-white shadow transition-all", checked ? "left-[18px]" : "left-0.5")} />
      </button>
      {label && <span className="type-small">{label}</span>}
    </label>
  );
}

export function InfoTip({ children }: { children: ReactNode }) {
  return (
    <Tooltip.Root delayDuration={150}>
      <Tooltip.Trigger asChild>
        <button type="button" className="inline-flex text-text-3 hover:text-text" aria-label="More information">
          <Info size={14} />
        </button>
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content sideOffset={6} className="type-small z-50 max-w-sm rounded-md bg-text px-3 py-2 text-surface shadow-[var(--shadow-2)]">
          {children}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

export function Tip({ content, children }: { content: ReactNode; children: ReactNode }) {
  return (
    <Tooltip.Root delayDuration={250}>
      <Tooltip.Trigger asChild>{children}</Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content sideOffset={6} className="type-small z-50 max-w-sm rounded-md bg-text px-3 py-2 text-surface shadow-[var(--shadow-2)]">
          {content}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

export function Dialog({ open, onOpenChange, title, description, children, footer, wide }: { open: boolean; onOpenChange: (open: boolean) => void; title: ReactNode; description?: ReactNode; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  return (
    <RadixDialog.Root open={open} onOpenChange={onOpenChange}>
      <RadixDialog.Portal>
        <RadixDialog.Overlay className="fixed inset-0 z-40 bg-black/30" />
        <RadixDialog.Content className={cn("fixed top-1/2 left-1/2 z-50 flex max-h-[88vh] w-[calc(100vw-32px)] -translate-x-1/2 -translate-y-1/2 flex-col rounded-xl border border-border bg-surface shadow-[var(--shadow-3)]", wide ? "max-w-4xl" : "max-w-lg")}>
          <header className="flex items-start gap-3 border-b border-border px-5 py-4">
            <div className="flex-1">
              <RadixDialog.Title className="type-title">{title}</RadixDialog.Title>
              {description && <RadixDialog.Description className="type-small mt-1 text-text-2">{description}</RadixDialog.Description>}
            </div>
            <RadixDialog.Close className="rounded-md p-1 text-text-2 hover:bg-surface-2" aria-label="Close">
              <X size={18} />
            </RadixDialog.Close>
          </header>
          <div className="min-h-0 flex-1 overflow-auto px-5 py-4">{children}</div>
          {footer && <footer className="flex justify-end gap-2 border-t border-border px-5 py-3">{footer}</footer>}
        </RadixDialog.Content>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}

export function Empty({ icon, title, children, action }: { icon?: ReactNode; title: ReactNode; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-14 text-center">
      {icon && <div className="text-text-3">{icon}</div>}
      <div className="type-subhead">{title}</div>
      {children && <div className="type-small max-w-md text-text-2">{children}</div>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function Notice({ tone = "info", children, className }: { tone?: "info" | "warn" | "error" | "ok"; children: ReactNode; className?: string }) {
  return (
    <div
      className={cn(
        "type-small rounded-lg border px-3 py-2",
        tone === "info" && "border-accent/30 bg-accent-soft text-accent-text",
        tone === "warn" && "border-warn/30 bg-warn-soft text-warn",
        tone === "error" && "border-neg/30 bg-neg-soft text-neg",
        tone === "ok" && "border-pos/30 bg-pos-soft text-pos",
        className,
      )}
    >
      {children}
    </div>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div className="type-small flex items-center gap-2 p-4 text-text-2">
      <Loader2 size={16} className="animate-spin" /> {label ?? "Loading"}
    </div>
  );
}

export function Stat({ label, value, sub, tone }: { label: ReactNode; value: ReactNode; sub?: ReactNode; tone?: "pos" | "neg" }) {
  return (
    <div className="min-w-0 rounded-lg border border-border bg-surface px-3.5 py-3">
      <div className="type-caption truncate text-text-2">{label}</div>
      <div className={cn("mt-1 truncate text-[20px] leading-7 font-semibold tracking-tight", tone === "pos" && "text-pos", tone === "neg" && "text-neg")}>{value}</div>
      {sub && <div className="type-caption truncate font-normal text-text-3">{sub}</div>}
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end gap-3 pb-4">
      <div className="min-w-[min(100%,30rem)] flex-1">
        <h1 className="type-display">{title}</h1>
        {subtitle && <p className="type-small mt-1 text-text-2">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center justify-end gap-2">{actions}</div>}
    </div>
  );
}
