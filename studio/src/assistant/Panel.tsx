import { ArrowUp, ArrowUpRight, Check, ChevronDown, History, Loader2, Maximize2, MessageSquareText, Minimize2, Plus, ShieldCheck, Square, TriangleAlert, X } from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { saveProvider, useAssistantStatus, useProviders, useThreads, type AssistantStatus, type Kept, type RunProgress, type ToolStep } from "@/api/assistant";
import { useRuns } from "@/api/client";
import { Prose } from "@/components/Prose";
import { Button, Spinner, StatusChip, Unread } from "@/components/ui";
import { cn, fmtTime } from "@/lib/format";
import { active, stageLabel } from "@/lib/status";
import { navigate, SCREENS, useScreen, type ScreenId } from "@/shell/router";
import { show, useAssistant, type Item } from "@/store/assistant";
import { useStudio } from "@/store/studio";
import { AnswerCardView } from "./Cards";
import { ProposalCard } from "./ProposalCard";

// What is worth asking on each screen. The assistant understands each of them without a model too.
const STARTERS: Partial<Record<ScreenId, string[]>> = {
  results: ["What does this run say?", "What moved since the run before it?", "Which policies matter most here?"],
  compare: ["Why do these two runs differ?", "Which policies moved most?", "What drove the change in profit?"],
  assumptions: ["Show the lapse rates", "What if deaths are 15% higher?", "Try the standard sensitivities"],
  policies: ["Which policies are the largest?", "What if 10% more policyholders lapse?"],
};
const ANYWHERE = ["What if 10% more policyholders lapse?", "What if interest is 1% lower?", "Try the standard sensitivities", "Compare the last two runs"];

/** The assistant beside the page, or over it where there is no room for both. */
export function AssistantPanel({ docked }: { docked: boolean }) {
  const { wide, hide, setWide, items, state, fresh, thread, resume } = useAssistant();
  const status = useAssistantStatus();
  const [earlier, setEarlier] = useState(false);
  const panel = useRef<HTMLElement>(null);

  // Closing it returns to where the person was working.
  const opener = useRef(document.activeElement as HTMLElement | null);
  useEffect(() => {
    const from = opener.current;
    return () => {
      if (document.activeElement === document.body) from?.focus?.();
    };
  }, []);

  return (
    <section
      ref={panel}
      data-assistant
      tabIndex={-1}
      aria-label="Assistant"
      onKeyDown={(event) => {
        if (event.key === "Escape" && !event.defaultPrevented) hide();
      }}
      className={cn(
        "flex min-h-0 flex-col border-l border-border bg-bg focus:outline-none",
        docked ? cn("shrink-0", wide ? "w-[min(46vw,760px)]" : "w-[420px]") : cn("slide-right fixed inset-y-0 right-0 z-30 w-full shadow-[var(--shadow-3)]", wide ? "md:w-[min(88vw,760px)]" : "sm:w-[440px]"),
      )}
    >
      <header className="flex h-[var(--topbar-height)] shrink-0 items-center gap-1 border-b border-border bg-surface px-4">
        <div className="min-w-0 flex-1">
          <h2 className="font-[family-name:var(--font-display)] text-[17px] leading-5 font-semibold">Assistant</h2>
          <p className="type-caption truncate font-normal text-text-2">{modelLine(status)}</p>
        </div>
        <Tool label="Earlier conversations" pressed={earlier} onClick={() => setEarlier(!earlier)} disabled={!status?.available}><History size={17} /></Tool>
        <Tool label="New conversation" onClick={() => { setEarlier(false); fresh(); }} disabled={!status?.available || (!items.length && !thread)}><Plus size={18} /></Tool>
        <span className="hidden md:block"><Tool label={wide ? "Make it narrower" : "Make it wider"} onClick={() => setWide(!wide)}>{wide ? <Minimize2 size={16} /> : <Maximize2 size={16} />}</Tool></span>
        <Tool label="Close the assistant (Esc)" onClick={hide}><X size={18} /></Tool>
      </header>
      {earlier ? <Earlier onOpen={(id) => { setEarlier(false); void resume(id); }} /> : status === null ? <SwitchOn /> : <Conversation available={!!status?.available} waiting={status === undefined} />}
      <span role="status" className="sr-only">{state === "asking" ? "The assistant is answering" : items.length ? spoken(items) : ""}</span>
    </section>
  );
}

const modelLine = (status: AssistantStatus | null | undefined) =>
  status === undefined ? " " : status === null ? "Not switched on" : !status.available ? "Not ready" : status.mode === "offline" ? "Plain requests only, no AI model" : `${status.provider?.model ?? ""}${status.provider?.local ? " · on this computer" : ""}`;

/** The end of the last answer in one line, for a screen reader; the figures are read in place. */
function spoken(items: Item[]): string {
  const from = items.map((i) => i.is).lastIndexOf("asked") + 1;
  return items.slice(from).map((i) => (i.is === "text" ? i.text.replace(/[*`#]/g, "") : i.is === "card" ? `Figure: ${i.card.title}.` : i.is === "proposal" && i.decision === "open" ? `Proposal to decide: ${i.proposal.title}.` : i.is === "error" ? i.message : "")).filter(Boolean).join(" ");
}

function Tool({ label, onClick, children, disabled, pressed }: { label: string; onClick: () => void; children: ReactNode; disabled?: boolean; pressed?: boolean }) {
  return (
    <button aria-label={label} title={label} aria-pressed={pressed} disabled={disabled} onClick={onClick} className={cn("grid size-9 place-items-center rounded-md text-text-2 enabled:hover:bg-surface-2 enabled:hover:text-text disabled:opacity-35", pressed && "bg-accent-soft text-accent-text")}>
      {children}
    </button>
  );
}

function SwitchOn() {
  return (
    <div className="p-5">
      <h3 className="type-title">The assistant is not switched on</h3>
      <p className="mt-1.5 text-text-2">Everything else works without it. To ask in your own words, close the studio and start it with this command instead of avk-studio:</p>
      <code className="mt-3 block rounded-lg border border-border bg-surface px-3 py-2 font-mono text-[13px]">avk-agents serve</code>
      <Button className="mt-4" onClick={() => navigate("ai")}>More about it</Button>
    </div>
  );
}

function Earlier({ onOpen }: { onOpen: (thread: string) => void }) {
  const threads = useThreads(true);
  const list = threads.data ?? [];
  return (
    <div className="scroll-thin min-h-0 flex-1 overflow-y-auto p-3">
      {threads.isPending && <Spinner label="Loading the conversations" />}
      {threads.error && !threads.data && <Unread what="Earlier conversations" error={threads.error} retry={threads.refetch} busy={threads.isFetching} />}
      {threads.isSuccess && !list.length && <p className="type-small p-3 text-text-2">No earlier conversation. What you ask is kept here.</p>}
      {list.map((t) => (
        <button key={t.thread_id} onClick={() => onOpen(t.thread_id)} className="mb-1 block w-full rounded-lg px-3 py-2.5 text-left hover:bg-surface">
          <span className="block truncate font-medium">{t.title || "Untitled"}</span>
          <span className="type-caption block font-normal text-text-2">{fmtTime(t.updated_at)}</span>
        </button>
      ))}
    </div>
  );
}

function Conversation({ available, waiting }: { available: boolean; waiting: boolean }) {
  const { items, suggestions, state, ask } = useAssistant();
  const screen = useScreen();
  const list = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);
  const top = useRef(0);
  useLayoutEffect(() => {
    const box = list.current;
    if (box && atEnd.current) box.scrollTop = box.scrollHeight;
  }, [items, suggestions, state]);
  const retry = [...items].reverse().find((i) => i.is === "asked");
  const last = items.at(-1);
  const thinking = state === "asking" && (last?.is === "asked" || (last?.is === "tools" && last.steps.every((s) => s.status !== "running")) || (last?.is === "proposal" && last.decision !== "open"));
  return (
    <>
      <div
        ref={list}
        tabIndex={-1}
        // relative: text for screen readers is placed absolutely, and must scroll with the answers
        className="scroll-thin relative min-h-0 flex-1 overflow-y-auto px-4 py-4 focus:outline-none"
        onScroll={(event) => {
          const box = event.currentTarget;
          // The answer may have grown since this scroll began: only moving up stops following it.
          if (box.scrollHeight - box.scrollTop - box.clientHeight < 60) atEnd.current = true;
          else if (box.scrollTop < top.current) atEnd.current = false;
          top.current = box.scrollTop;
        }}
      >
        {!waiting && !available && (
          <div>
            <h3 className="type-title">The assistant is not ready</h3>
            <p className="mt-1.5 text-text-2">It has no model to answer with. Choose one in AI settings; some are free, and some run on this computer.</p>
            <Button variant="primary" className="mt-4" onClick={() => navigate("ai")}>Open AI settings</Button>
          </div>
        )}
        {available && !items.length && (
          <div>
            <p className="type-title text-pretty">Say what you want to know or change.</p>
            <p className="type-small mt-1 text-text-2">Nothing runs before you approve it, and every figure opens its source.</p>
            <Ideas items={STARTERS[screen] ?? ANYWHERE} onPick={(text) => void ask(text)} />
          </div>
        )}
        <div className="mx-auto flex max-w-[680px] flex-col gap-3.5">
          {items.map((item, i) => <Entry key={i} item={item} onRetry={retry?.is === "asked" && state === "idle" ? () => void ask(retry.text) : undefined} />)}
          {thinking && <div className="flex items-center gap-1.5 py-1" aria-hidden="true">{[0, 1, 2].map((i) => <span key={i} className="thinking size-1.5 rounded-full bg-accent" style={{ animationDelay: `${i * 0.16}s` }} />)}</div>}
          {suggestions.length > 0 && state === "idle" && <Ideas items={suggestions} onPick={(text) => void ask(text)} />}
        </div>
      </div>
      <Composer available={available} />
    </>
  );
}

const Ideas = ({ items, onPick }: { items: string[]; onPick: (text: string) => void }) => (
  <ul className="mt-3 flex flex-col items-start gap-1.5" aria-label="Suggestions">
    {items.slice(0, 5).map((text) => (
      <li key={text} className="max-w-full">
        <button onClick={() => onPick(text)} className="type-small rounded-2xl border border-border bg-surface px-3 py-1.5 text-left font-medium text-accent-text transition-colors hover:border-accent/60 hover:bg-accent-soft">{text}</button>
      </li>
    ))}
  </ul>
);

function Entry({ item, onRetry }: { item: Item; onRetry?: () => void }) {
  switch (item.is) {
    case "asked":
      return <div className="mt-2 max-w-[88%] self-end rounded-2xl rounded-br-md bg-accent-soft px-3.5 py-2 break-words whitespace-pre-wrap text-accent-text first:mt-0"><span className="sr-only">You: </span>{item.text}</div>;
    case "text":
      return <Prose text={item.text} className="break-words" />;
    case "tools":
      return <Steps steps={item.steps} />;
    case "card":
      return <AnswerCardView card={item.card} />;
    case "proposal":
      return <ProposalCard proposal={item.proposal} decision={item.decision} />;
    case "run":
      return <RunLine run={item.run} />;
    case "build":
      return (
        <Row onClick={() => navigate("builds")} action="Follow">
          <span className="font-medium">Building the product</span> <span className="text-text-2">{stageLabel(item.build.stage)}{item.build.detail ? `. ${item.build.detail}` : ""}</span>
        </Row>
      );
    case "kept":
      return <KeptBack by={item.by} onRetry={onRetry} />;
    case "opened":
      return <Row quiet onClick={() => show(item.screen, item.run, item.other)} action="Go there">Opened {SCREENS.find((s) => s.id === item.screen)?.label}</Row>;
    case "error":
      return (
        <div className="type-small rounded-xl border border-neg/30 bg-neg-soft px-3.5 py-2.5">
          <p className="flex gap-2"><TriangleAlert size={15} className="mt-0.5 shrink-0 text-neg" aria-hidden="true" /><span className="min-w-0 break-words">{item.message}{item.action && !["retry", "settings"].includes(item.action) && ` ${item.action}`}</span></p>
          <div className="mt-2 flex gap-2 empty:hidden">
            {/settings/i.test(item.action ?? "") && <Button size="sm" onClick={() => navigate("ai")}>Open AI settings</Button>}
            {onRetry && <Button size="sm" onClick={onRetry}>Ask again</Button>}
          </div>
        </div>
      );
  }
}

/** Single policies stay here until the person says otherwise, for this AI and from now on. */
function KeptBack({ by, onRetry }: { by: Kept; onRetry?: () => void }) {
  const client = useQueryClient();
  const sent = !!useProviders(true).data?.find((p) => p.id === by.id)?.policies;
  const allow = useMutation({ mutationFn: () => saveProvider(by.id, { model: by.model, policies: true }), onSuccess: () => client.invalidateQueries({ queryKey: ["assistant", "providers"] }) });
  return (
    <div className="type-small flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border border-border bg-surface px-3.5 py-2.5" role="note">
      <p className="min-w-48 flex-1">
        <ShieldCheck size={15} className="mr-1.5 inline-block align-text-bottom text-accent" aria-hidden="true" />
        {sent ? <>{by.name} gets single policies now, also those in this conversation. You can change this in AI settings.</> : <>{by.name} did not get the single policies in this result. They stay on this computer until you allow it.</>}
        {allow.error && <span className="block text-neg">{allow.error.message}</span>}
      </p>
      {!sent ? <Button size="sm" busy={allow.isPending} onClick={() => allow.mutate()}>Send single policies to {by.name}</Button> : onRetry && <Button size="sm" onClick={onRetry}>Ask again</Button>}
    </div>
  );
}

function Row({ children, action, onClick, quiet }: { children: ReactNode; action: string; onClick: () => void; quiet?: boolean }) {
  return (
    <button onClick={onClick} className={cn("type-small group flex w-full items-center gap-2 text-left", quiet ? "text-text-2" : "rounded-xl border border-border bg-surface px-3.5 py-2.5 shadow-[var(--shadow-1)] hover:border-accent/60")}>
      <span className="min-w-0 flex-1">{children}</span>
      <span className="inline-flex items-center gap-0.5 font-medium text-accent-text group-hover:underline">{action} <ArrowUpRight size={13} aria-hidden="true" /></span>
    </button>
  );
}

/** What was looked up, as one quiet line that opens to the steps. */
function Steps({ steps }: { steps: ToolStep[] }) {
  const [open, setOpen] = useState(false);
  const now = steps.find((s) => s.status === "running");
  const failed = steps.filter((s) => s.status === "failed").length;
  const last = steps[steps.length - 1];
  const line = now ? now.label : steps.length === 1 ? last.label : `${last.label} and ${steps.length - 1} more step${steps.length === 2 ? "" : "s"}`;
  const mark = (s: ToolStep["status"]) => (s === "running" ? <Loader2 size={13} className="animate-spin text-accent" aria-label="Under way" /> : s === "failed" ? <TriangleAlert size={13} className="text-warn" aria-label="Did not work" /> : <Check size={13} className="text-pos" aria-label="Done" />);
  return (
    <div className="type-small text-text-2">
      <button aria-expanded={open} onClick={() => setOpen(!open)} className="flex max-w-full items-center gap-1.5 hover:text-text">
        <span className="shrink-0">{mark(now ? "running" : failed ? "failed" : "done")}</span>
        <span className="truncate">{line}</span>
        <ChevronDown size={13} className={cn("shrink-0 transition-transform", open && "rotate-180")} aria-hidden="true" />
      </button>
      {open && (
        <ul className="mt-1.5 ml-1.5 flex flex-col gap-1 border-l border-border pl-3.5">
          {steps.map((s) => <li key={s.id} className="flex gap-1.5"><span className="mt-0.5 shrink-0">{mark(s.status)}</span><span>{s.label}{s.summary && <span className="block text-text-3">{s.summary}</span>}</span></li>)}
        </ul>
      )}
    </div>
  );
}

function RunLine({ run }: { run: RunProgress }) {
  const busy = active(run.status);
  const done = run.status === "completed";
  return (
    <div className="rounded-xl border border-border bg-surface px-3.5 py-3 shadow-[var(--shadow-1)]">
      <div className="flex items-center gap-2">
        <span className="min-w-0 flex-1 truncate font-semibold" title={run.title}>{run.title}</span>
        <StatusChip status={run.status} detail={busy && run.stage && run.stage !== run.status ? stageLabel(run.stage) : undefined} />
      </div>
      {busy && (
        <div className="mt-2.5 h-1.5 overflow-hidden rounded-full bg-surface-2" role="progressbar" aria-label={run.title} aria-valuemin={0} aria-valuemax={100} aria-valuenow={run.progress === null ? undefined : Math.round(run.progress * 100)}>
          <div className="progress-live h-full rounded-full bg-accent transition-[width] duration-500" style={{ width: `${run.progress === null ? 100 : Math.max(4, run.progress * 100)}%` }} />
        </div>
      )}
      {!busy && <button className="type-small mt-1.5 inline-flex items-center gap-0.5 font-medium text-accent-text hover:underline" onClick={() => show("results", run.run_id, null)}>{done ? "Open the results" : "See what happened"} <ArrowUpRight size={13} aria-hidden="true" /></button>}
    </div>
  );
}

/** What the next question is about, as the assistant is told it. */
function useLookingAt(): string {
  const screen = useScreen();
  const { openRun, compare, runFile } = useStudio();
  const runs = useRuns().data?.runs ?? [];
  const name = (id: string | null) => runs.find((r) => r.id === id)?.label;
  const label = SCREENS.find((s) => s.id === screen)?.label ?? "";
  const about = screen === "compare" ? [name(compare[0]), name(compare[1])].filter(Boolean).join(" and ") : ["results", "audit", "packs"].includes(screen) ? name(openRun) : ["setup", "product", "assumptions", "policies"].includes(screen) ? runFile : null;
  return about ? `${label}: ${about}` : label;
}

function Composer({ available }: { available: boolean }) {
  const { ask, stop, state, focus } = useAssistant();
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const looking = useLookingAt();
  const asking = state === "asking";
  // On a touch screen this would raise the keyboard over the answer.
  useEffect(() => {
    // On a touch screen the keyboard would cover the answer, so the panel itself takes the focus.
    const touch = window.matchMedia?.("(pointer: coarse)").matches;
    (touch ? box.current?.closest<HTMLElement>("[data-assistant]") : box.current)?.focus({ preventScroll: true });
  }, [focus, available]);
  useLayoutEffect(() => {
    if (!box.current) return;
    box.current.style.height = "auto";
    box.current.style.height = `${Math.min(box.current.scrollHeight, 168)}px`;
  }, [text]);
  const send = () => {
    if (!text.trim() || asking || !available) return;
    void ask(text);
    setText("");
  };
  return (
    <form className="shrink-0 border-t border-border bg-surface p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]" onSubmit={(event) => { event.preventDefault(); send(); }}>
      <div className="mx-auto max-w-[680px]">
        <p className="type-caption mb-1.5 flex items-center gap-1.5 truncate font-normal text-text-2" title={`The assistant is told what is on screen: ${looking}`}><MessageSquareText size={12} aria-hidden="true" /> <span className="truncate">Looking at {looking}</span></p>
        <div className="flex items-end gap-2 rounded-xl border border-border-strong/50 bg-surface p-1.5 pl-3 focus-within:border-accent focus-within:shadow-[0_0_0_3px_var(--focus)]">
          <textarea
            ref={box}
            rows={1}
            value={text}
            disabled={!available}
            aria-label="Ask the assistant"
            placeholder="Ask, or say what to change"
            className="min-h-9 min-w-0 flex-1 resize-none bg-transparent py-2 leading-5 placeholder:text-text-3 focus:outline-none max-md:text-[16px]"
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
              event.preventDefault();
              send();
            }}
          />
          {asking ? (
            <Button type="button" className="size-9 px-0" aria-label="Stop answering" title="Stop answering" onClick={stop}><Square size={13} /></Button>
          ) : (
            <Button type="submit" variant="primary" className="size-9 px-0" aria-label="Send" title="Send (Enter)" disabled={!text.trim() || !available}><ArrowUp size={17} /></Button>
          )}
        </div>
      </div>
    </form>
  );
}
