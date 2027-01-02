import * as RadixDialog from "@radix-ui/react-dialog";
import * as Tooltip from "@radix-ui/react-tooltip";
import { ChevronDown, Info, Loader2, RefreshCw, X } from "lucide-react";
import { forwardRef, useRef, type ButtonHTMLAttributes, type InputHTMLAttributes, type KeyboardEvent, type ReactNode } from "react";
import { cn, exact, fmtCell, NONE } from "@/lib/format";
import { statusOf, TONE_CLASS, type Tone } from "@/lib/status";
import { navigate, SCREENS, useScreen } from "@/shell/router";
import { useStudio } from "@/store/studio";

type Variant = "primary" | "secondary" | "ghost" | "danger" | "destroy";

export const Button = forwardRef<
  HTMLButtonElement,
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md"; busy?: boolean; icon?: ReactNode }
>(function Button({ variant = "secondary", size = "md", busy, icon, className, children, disabled, onClick, ...rest }, ref) {
  return (
    <button
      ref={ref}
      disabled={disabled}
      // A busy button keeps the focus, so the keyboard is not sent back to the top of the page.
      aria-disabled={busy || undefined}
      onClick={busy ? (event) => event.preventDefault() : onClick}
      aria-busy={busy || undefined}
      className={cn(
        "inline-flex shrink-0 items-center justify-center gap-1.5 rounded-md font-medium whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-50 aria-disabled:cursor-not-allowed aria-disabled:opacity-50",
        size === "sm" ? "h-7 px-2.5 text-[13px]" : "h-9 px-3.5",
        variant === "primary" && "bg-gradient-to-b from-accent-2 to-accent text-on-accent shadow-[inset_0_1px_0_rgba(255,255,255,0.18),var(--shadow-1)] enabled:hover:brightness-110",
        variant === "secondary" && "border border-border bg-surface text-text shadow-[var(--shadow-1)] enabled:hover:border-border-strong enabled:hover:bg-surface-2",
        variant === "ghost" && "text-text-2 hover:bg-surface-2 hover:text-text",
        variant === "danger" && "border border-neg/40 bg-surface text-neg hover:bg-neg-soft",
        variant === "destroy" && "bg-neg text-white hover:brightness-110 dark:text-[#2a0d0a]",
        className,
      )}
      {...rest}
    >
      {busy ? <Loader2 size={14} className="animate-spin" /> : icon}
      {children}
    </button>
  );
});

export function Card({ title, actions, children, className, subtitle, padded = true, icon }: { title?: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; padded?: boolean; icon?: ReactNode }) {
  return (
    <section className={cn("min-w-0 rounded-xl border border-border bg-surface shadow-[var(--shadow-1)]", className)}>
      {(title || actions) && (
        <header className="flex min-h-13 flex-wrap items-center gap-x-3 gap-y-2 border-b border-border px-4 py-2.5">
          {icon && <div className="grid size-8 shrink-0 place-items-center rounded-lg bg-accent-soft text-accent">{icon}</div>}
          <div className="min-w-[min(100%,16rem)] flex-1">
            {title && <h2 className="type-subhead break-words">{title}</h2>}
            {subtitle && <div className="type-caption font-normal break-words text-text-2">{subtitle}</div>}
          </div>
          {actions && <div className="flex max-w-full flex-wrap items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={padded ? "p-4" : "scroll-thin overflow-x-auto rounded-b-xl"}>{children}</div>
    </section>
  );
}

/** A suggestion to press, in a row of others. */
export const idea = "type-small rounded-2xl border border-border bg-surface px-3 py-1.5 font-medium text-accent-text enabled:hover:border-accent/60 enabled:hover:bg-accent-soft disabled:opacity-60";

const chip = "font-sans tracking-normal type-caption inline-flex min-h-6 max-w-full items-center gap-1.5 rounded-full px-2.5 whitespace-nowrap";

/** A short fact about something: its kind, format or unit. States use `StatusChip`. */
export function Chip({ tone = "neutral", children, className, title }: { tone?: Tone; children: ReactNode; className?: string; title?: string }) {
  return (
    <span title={title} className={cn(chip, TONE_CLASS[tone], className)}>
      {children}
    </span>
  );
}

/** Where something stands, in the one vocabulary of every screen (lib/status.ts). `detail` adds
 * what is particular to it now, such as the stage of a run. */
export function StatusChip({ status, detail, className }: { status: string; detail?: ReactNode; className?: string }) {
  const { label, tone, icon: Icon } = statusOf(status);
  return (
    <span className={cn(chip, TONE_CLASS[tone], className)} title={status === label.toLowerCase() ? undefined : status}>
      <Icon size={12} className={cn("shrink-0", tone === "live" && "animate-spin")} aria-hidden="true" />
      {label}
      {detail && <span className="truncate font-normal">· {detail}</span>}
    </span>
  );
}

/** A number to read, with its exact value in the tooltip. The closing bracket of a negative
 * hangs outside the column, so that its digits stay under those of the other numbers. */
export function Num({ value, format }: { value: unknown; format?: (value: number) => string }) {
  const text = fmtCell(value, format);
  if (text === NONE) return <span className="text-text-3">{NONE}</span>;
  return <span title={exact(value)}>{text.endsWith(")") ? <>{text.slice(0, -1)}<span className="-mr-[0.36em]">)</span></> : text}</span>;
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
  "h-9 w-full min-w-0 rounded-md border border-border bg-surface px-2.5 text-[14px] transition-colors placeholder:text-text-3 enabled:hover:border-border-strong focus:border-accent focus:shadow-[0_0_0_3px_var(--focus)] focus:outline-none disabled:cursor-not-allowed disabled:bg-surface-2 disabled:text-text-2";

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement> & { edited?: boolean }>(function Input({ className, edited, ...rest }, ref) {
  return <input ref={ref} className={cn(inputClass, edited && "border-edit-border bg-edit", className)} {...rest} />;
});

/** A number input that keeps the typed text while editing and reports finite numbers. */
export function NumberInput({ value, onChange, edited, step, min, max, className, placeholder, disabled, label }: { label?: string; value: number | null | undefined; onChange: (value: number | null) => void; edited?: boolean; step?: number | string; min?: number; max?: number; className?: string; placeholder?: string; disabled?: boolean }) {
  return (
    <Input
      type="number"
      aria-label={label}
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

export function Select({ value, onChange, options, className, edited, disabled, label }: { label?: string; value: string; onChange: (value: string) => void; options: (string | [string, string])[]; className?: string; edited?: boolean; disabled?: boolean }) {
  const shown = options.map((option): [string, string] => (Array.isArray(option) ? option : [option, option])).find(([key]) => key === value)?.[1];
  return (
    <span className={cn("relative inline-block h-9 w-full align-middle", className)}>
      <select
        aria-label={label}
        title={shown}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
        className={cn(inputClass, "h-full appearance-none truncate pr-8", !value && "text-text-2", edited && "border-edit-border bg-edit")}
      >
        {options.map((option) => {
          const [key, text] = Array.isArray(option) ? option : [option, option];
          return (
            <option key={key} value={key}>
              {text}
            </option>
          );
        })}
      </select>
      <ChevronDown size={15} className="pointer-events-none absolute top-1/2 right-2.5 -translate-y-1/2 text-text-3" aria-hidden="true" />
    </span>
  );
}

/** Arrow keys move the choice within a radio group, as they do in a native one. */
export function radioKeys(event: KeyboardEvent<HTMLElement>) {
  const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
  if (!step) return;
  event.preventDefault();
  const radios = Array.from(event.currentTarget.querySelectorAll<HTMLElement>("[role=radio]:not(:disabled)"));
  const next = radios[(radios.indexOf(document.activeElement as HTMLElement) + step + radios.length) % radios.length];
  next?.focus();
  next?.click();
}

/** `disabled` names the options that cannot be chosen, each with the reason. */
export function Segmented<T extends string>({ value, onChange, options, className, label, disabled = {} }: { value: T; onChange: (value: T) => void; options: [T, ReactNode][]; className?: string; label?: string; disabled?: Partial<Record<T, string>> }) {
  const reachable = options.some(([key]) => key === value) ? value : options[0]?.[0];
  return (
    <div className={cn("inline-flex w-fit max-w-full flex-wrap rounded-lg border border-border bg-surface-2 p-0.5", className)} role="radiogroup" aria-label={label} onKeyDown={radioKeys}>
      {options.map(([key, text]) => (
        <button
          key={key}
          type="button"
          role="radio"
          aria-checked={value === key}
          tabIndex={key === reachable ? 0 : -1}
          disabled={key in disabled && key !== value}
          title={disabled[key]}
          onClick={() => onChange(key)}
          className={cn("type-small h-8 rounded-md px-3 font-medium text-text-2 transition-colors hover:text-text disabled:opacity-50", value === key && "bg-surface text-accent-text shadow-[var(--shadow-1)]")}
        >
          {text}
        </button>
      ))}
    </div>
  );
}

export function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (value: boolean) => void; label?: ReactNode }) {
  return (
    <label className="inline-flex cursor-pointer items-center gap-2 select-none">
      <button
        type="button"
        role="switch"
        aria-checked={checked}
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

/** For a window that a state opens: closing it returns to what the person pressed, or to the page. */
export function useFocusBack() {
  const from = useRef<Element | null>(null);
  return {
    onOpenAutoFocus: () => { from.current = document.activeElement; },
    onCloseAutoFocus: (event: Event) => {
      event.preventDefault();
      const back = from.current?.isConnected && from.current !== document.body ? from.current : document.querySelector("main");
      if (back instanceof HTMLElement) back.focus({ preventScroll: true });
    },
  };
}

export function Dialog({ open, onOpenChange, title, description, children, footer, wide }: { open: boolean; onOpenChange: (open: boolean) => void; title: ReactNode; description?: ReactNode; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  const focus = useFocusBack();
  return (
    <RadixDialog.Root open={open} onOpenChange={onOpenChange}>
      <RadixDialog.Portal>
        <RadixDialog.Overlay className="veil fixed inset-0 z-40" />
        <RadixDialog.Content {...focus} className={cn("fixed top-1/2 left-1/2 z-50 flex max-h-[88vh] w-[calc(100vw-32px)] -translate-x-1/2 -translate-y-1/2 flex-col rounded-2xl border border-border bg-surface shadow-[var(--shadow-3)]", wide ? "max-w-4xl" : "max-w-lg")}>
          <header className="flex items-start gap-3 border-b border-border px-5 py-4">
            <div className="flex-1">
              <RadixDialog.Title className="type-title">{title}</RadixDialog.Title>
              {description && <RadixDialog.Description className="type-small mt-1 text-text-2">{description}</RadixDialog.Description>}
            </div>
            <RadixDialog.Close className="-mr-1 rounded-md p-1.5 text-text-2 hover:bg-surface-2 hover:text-text" aria-label="Close">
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
      <div className="relative mb-1 grid size-20 place-items-center rounded-full bg-accent-soft text-accent">
        <svg viewBox="0 0 80 80" className="absolute inset-0 size-20 text-accent/30" aria-hidden="true">
          <path d="M14 26c14 1 22 6 30 16s14 16 24 17" stroke="currentColor" strokeWidth="2" fill="none" strokeDasharray="3 4" />
        </svg>
        <div className="relative">{icon ?? <Sparkle />}</div>
      </div>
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

const errorText = (error: unknown) => error instanceof Error ? error.message : "Try that action again.";

export function Problem({ error }: { error: unknown }) {
  return error ? <div role="alert"><Notice tone="error">{errorText(error)}</Notice></div> : null;
}

export function Table({ headings, label = headings[0] + " table", numeric = [], children }: {
  label?: string; headings: string[]; numeric?: number[]; children: ReactNode;
}) {
  return <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={label}>
    <table className="grid-table w-full tabular-nums">
      <thead><tr>{headings.map((heading, i) =>
        <th key={heading} scope="col" className={numeric.includes(i) ? "num" : undefined}>{heading}</th>)}</tr></thead>
      <tbody>{children}</tbody>
    </table>
  </div>;
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div role="status" className="type-small flex items-center gap-2 p-4 text-text-2">
      <Loader2 size={16} className="animate-spin text-accent" aria-hidden="true" /> {label ?? "Loading"}
    </div>
  );
}

/** The place of something on its way, so that nothing moves when it arrives. */
export const Skeleton = ({ className }: { className?: string }) => <div aria-hidden="true" className={cn("animate-pulse rounded-lg bg-surface-2", className)} />;

const reason = (error: unknown) => (error instanceof Error ? error.message : String(error));

/** Something that could not be read, with why and the way to ask again. */
export function Unread({ what, error, retry, busy, children }: { what: string; error: unknown; retry: () => unknown; busy?: boolean; children?: ReactNode }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border border-neg/30 bg-neg-soft p-4">
      <div className="min-w-0 flex-1">
        <div className="font-semibold text-neg">{what} could not be read</div>
        <div className="type-small break-words text-text">{reason(error)}</div>
      </div>
      <div className="flex flex-wrap gap-2">
        {children}
        <Button size="sm" icon={<RefreshCw size={13} />} busy={busy} onClick={() => void retry()}>
          Try again
        </Button>
      </div>
    </div>
  );
}

/** `hint` is what the whole tile says on hover; without one, the label and note show their full text. */
export function Stat({ label, value, sub, hint }: { label: ReactNode; value: ReactNode; sub?: ReactNode; hint?: string }) {
  return (
    <div className="@container relative min-w-0 overflow-hidden rounded-xl border border-border bg-surface px-4 py-3 shadow-[var(--shadow-1)]">
      <span className="absolute inset-x-0 top-0 h-[3px] bg-accent/70" />
      <div className="type-caption line-clamp-3 text-text-2" title={hint ?? (typeof label === "string" ? label : undefined)}>{label}</div>
      {/* A long figure gets smaller in a narrow tile. It is never cut. */}
      <div className="type-figure mt-1 text-[clamp(15px,11cqi,24px)] leading-8 [overflow-wrap:anywhere]">{value}</div>
      {sub && <div className="type-caption line-clamp-2 font-normal text-text-3" title={hint ?? (typeof sub === "string" ? sub : undefined)}>{sub}</div>}
    </div>
  );
}

/** Nothing to read yet. Home makes a run from nothing, with a demo or a list of one's own. */
export function NoRun({ icon, title = "No finished run yet", children }: { icon: ReactNode; title?: string; children: ReactNode }) {
  return <Card><Empty icon={icon} title={title} action={<Button variant="primary" onClick={() => navigate("home")}>Start on Home</Button>}>{children}</Empty></Card>;
}

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  const id = useScreen();
  const screen = SCREENS.find((s) => s.id === id);
  const Icon = screen?.icon;
  const every = useStudio((s) => s.every);
  const eyebrow = screen ? (screen.step && every ? `${screen.group} · step ${screen.step} of 5` : screen.group) : null;
  return (
    <div className="relative mb-1 overflow-hidden rounded-2xl border border-border bg-surface px-4 py-4 shadow-[var(--shadow-1)] @3xl/main:px-6 @3xl/main:py-5">
      <RunOff className="pointer-events-none absolute top-0 right-0 hidden h-full w-[440px] text-accent @5xl/main:block" />
      <div className="relative flex flex-wrap items-end gap-4">
        <div className="flex min-w-[min(100%,28rem)] flex-1 items-start gap-4">
          {Icon && (
            <div className="hidden size-12 shrink-0 place-items-center @xl/main:grid rounded-2xl bg-gradient-to-br from-accent-2 to-accent text-on-accent shadow-[var(--shadow-2)]">
              <Icon size={22} />
            </div>
          )}
          <div className="min-w-0">
            {eyebrow && <div className="type-overline text-warn">{eyebrow}</div>}
            <h1 className="type-display break-words">{title}</h1>
            {subtitle && <p className="type-small mt-1 max-w-3xl text-text-2">{subtitle}</p>}
          </div>
        </div>
        {actions && <div className="flex max-w-full min-w-0 flex-wrap items-center gap-2 @3xl/main:justify-end">{actions}</div>}
      </div>
    </div>
  );
}

/** Decreasing lives in force: three run-off curves over projection steps, drawn faintly. */
export function RunOff({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 460 140" preserveAspectRatio="xMaxYMid slice" className={className} aria-hidden="true">
      <g fill="none" stroke="currentColor" strokeLinecap="round">
        <path d="M40 22 C150 24 210 44 270 74 S390 128 460 132" strokeWidth="2" opacity="0.22" />
        <path d="M40 44 C140 46 220 66 280 92 S400 132 460 136" strokeWidth="1.5" opacity="0.14" />
        <path d="M80 30 h40 v8 h40 v10 h40 v12 h40 v14 h40 v12 h40 v10 h40 v8 h40" strokeWidth="1.2" strokeDasharray="2 5" opacity="0.28" />
      </g>
      <circle cx="40" cy="22" r="4.5" fill="var(--signal)" opacity="0.8" />
    </svg>
  );
}

function Sparkle() {
  return (
    <svg viewBox="0 0 24 24" className="size-7" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M4 6h3v3h3v3h3v3h3v2h4" />
      <circle cx="4" cy="6" r="1.6" fill="var(--signal)" stroke="none" />
    </svg>
  );
}
