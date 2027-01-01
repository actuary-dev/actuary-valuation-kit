import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, ArrowUp, BarChart3, Download, FileInput, FolderOpen, GitCompare, Loader2, MessageSquareText, Play, Sparkles, type LucideIcon } from "lucide-react";
import { Suspense, useEffect, useRef, useState } from "react";
import { useAssistantStatus } from "@/api/assistant";
import { exportRun, useCapabilities, useCatalog, useRunFiles, useRuns, useWorkspaces } from "@/api/client";
import type { RunMeta } from "@/api/types";
import { Button, idea, Notice, RunOff, StatusChip, Unread } from "@/components/ui";
import { useReview } from "@/features/RunReview";
import { cn, fmtTime, runTypeLabel } from "@/lib/format";
import { productLabel } from "@/lib/labels";
import { matching, questionsFor, tasksOf, type Question, type Task } from "@/lib/questions";
import { takeCases } from "@/lib/capabilities";
import { late } from "@/shell/late";
import { navigate } from "@/shell/router";
import { useAssistant } from "@/store/assistant";
import { useConnection } from "@/store/connection";
import { makeDemo, useQuickRun } from "@/store/quickRun";
import { useStudio } from "@/store/studio";

const LinkDialog = late(() => import("@/features/BookDialogs").then((m) => m.LinkDialog));
const ICONS: Record<Question["deed"]["is"], LucideIcon> = { excel: Download, run: Play, read: BarChart3, compare: GitCompare, page: ArrowRight, ask: MessageSquareText };

/** The first page: one question, answered by a run, a comparison or the assistant. */
export function HomeScreen() {
  const { workspace } = useStudio();
  const workspaces = useWorkspaces();
  const runs = useRuns();
  const list = workspaces.data?.workspaces ?? [];
  // The book from which another one was asked for: as soon as the new one is open, it is asked about.
  const [another, setAnother] = useState<string | null>(null);
  const newcomer = workspaces.isSuccess && (!list.length || (!!another && another === workspace));
  const book = list.find((w) => w.id === workspace);

  if (workspaces.error && !workspaces.data) return <Unread what="Your books" error={workspaces.error} retry={workspaces.refetch} busy={workspaces.isFetching} />;
  return (
    <div className="relative">
      <RunOff className="pointer-events-none absolute -top-6 right-0 hidden h-36 w-[520px] text-accent @3xl/main:block" />
      <div className="relative grid grid-cols-1 gap-x-10 gap-y-8 pt-4 @3xl/main:pt-12 @5xl/main:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0">
          <h1 className="font-[family-name:var(--font-display)] text-[32px] leading-[1.12] font-semibold tracking-[-0.02em] text-balance @3xl/main:text-[44px]">What do you want to find out?</h1>
          {newcomer ? <Newcomer /> : <Asking book={book?.name} runs={runs.data?.runs ?? []} />}
        </div>
        {newcomer && list.length > 0 && <div><Button variant="ghost" onClick={() => setAnother(null)}>Back to {book?.name ?? "my book"}</Button></div>}
        {!newcomer && <Recent another={() => setAnother(workspace)} runs={runs.data?.runs ?? []} loading={runs.isPending} name={(id) => list.find((w) => w.id === id)?.name} />}
      </div>
    </div>
  );
}

function Asking({ book, runs }: { book?: string; runs: RunMeta[] }) {
  const { workspace, runFile, openRun, setOpenRun, setCompare, setPart, setAuditRun, setAuditPolicy } = useStudio();
  const catalog = useCatalog();
  const capabilities = useCapabilities().data?.capabilities ?? [];
  const files = useRunFiles(workspace);
  const books = useWorkspaces();
  const status = useAssistantStatus();
  const assistant = useAssistant();
  const quick = useQuickRun();
  const client = useQueryClient();
  const online = useConnection((s) => s.state === "online");
  const review = useReview((s) => s.show);
  const [text, setText] = useState("");
  // A half-typed question is not judged: only what was sent, or what stands after a pause.
  const [settled, setSettled] = useState("");
  useEffect(() => {
    const pause = setTimeout(() => setSettled(text), 1500);
    return () => clearTimeout(pause);
  }, [text]);
  const box = useRef<HTMLTextAreaElement>(null);
  const answers = !!status?.available;
  // The run file in the header answers first, else the one with the latest valuation date.
  const list = [...(files.data?.run_files ?? [])].sort((a, b) => Number(b.file === runFile) - Number(a.file === runFile) || (b.valuation_date ?? "").localeCompare(a.valuation_date ?? ""));
  const shocks = [...new Set(list.flatMap((f) => takeCases(capabilities, f.products)).flatMap((code) => catalog.data?.[code]?.supported_shocks ?? []))];
  const live = answers && status.mode !== "offline";
  const questions = questionsFor(list, runs, workspace, shocks, text, openRun, books.data?.workspaces);
  // A connected model reads any sentence. Without one, the questions the sentence fits are shown.
  const fits = matching(live ? "" : text, questions);
  const shown = answers && !fits.length ? matching("", questions) : fits;
  const tasks = tasksOf(questions, runs, workspace);
  // What the ten tasks do not lead to already: capital, IFRS 17 and the like.
  const also = matching("", questions).filter((q) => !tasks.some((t) => t.deed === q.deed) && q.id !== "read");
  const lost = !answers && !!text.trim() && settled === text && !shown.length;

  const put = (question: string) => {
    if (!question.trim()) return box.current?.focus();
    assistant.fresh();
    assistant.show(true);
    void assistant.ask(question);
    setText("");
  };
  const choose = async (q: Pick<Question, "id" | "deed">) => {
    // What the book itself can answer needs no assistant: the run or the page is the answer.
    if (q.deed.is === "read") {
      setOpenRun(q.deed.run);
      setPart(q.deed.part ?? null);
      setAuditPolicy(q.deed.policy ?? null);
      navigate("results");
    } else if (q.deed.is === "ask") {
      assistant.show();
    } else if (q.deed.is === "page") {
      if (q.deed.run) setOpenRun(q.deed.run);
      setAuditRun(q.deed.run ?? null);
      setAuditPolicy(null);
      navigate(q.deed.screen);
    } else if (q.deed.is === "excel") {
      excel.mutate({ run: q.deed.run, name: q.deed.name });
    } else if (q.deed.is === "compare") {
      setCompare([q.deed.a, q.deed.b]);
      navigate("compare");
    } else if (q.deed.is === "run" && workspace) {
      const { cases, label = "" } = q.deed;
      const outcome = await quick.start(workspace, q.deed.file, q.id, cases && { label, settings: { Cases: cases } });
      if (outcome?.is === "review") review();
      if (outcome?.is !== "started") return;
      void client.invalidateQueries({ queryKey: ["runs"] });
      setOpenRun(outcome.run);
      navigate("results");
    }
  };
  const excel = useMutation({ mutationFn: ({ run, name }: { run: string; name: string }) => exportRun(run, name) });
  const submit = () => {
    setSettled(text);
    const asked = questions.find((q) => q.text.toLowerCase() === text.trim().toLowerCase() && !(answers && q.talk)) ?? (answers && (live || fits[0]?.talk || !fits[0]?.asked?.test(text)) ? undefined : fits[0]);
    if (asked) void choose(asked);
    else if (answers) put(text);
  };

  return (
    <>
      <form
        className="mt-5 rounded-2xl border border-border-strong/45 bg-surface p-2 shadow-[var(--shadow-2)] transition-shadow focus-within:border-accent focus-within:shadow-[0_0_0_4px_var(--focus),var(--shadow-2)]"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <textarea
          ref={box}
          rows={2}
          value={text}
          aria-label="Your question"
          autoFocus
          placeholder="Say it in your own words, for example: what if deaths go up by 10%?"
          className="block w-full resize-none bg-transparent px-3 pt-2.5 text-[17px] leading-7 placeholder:text-text-3 focus:outline-none"
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
            event.preventDefault();
            submit();
          }}
        />
        <div className="flex items-center gap-2 pt-1 pl-3">
          <span className="type-small min-w-0 flex-1 truncate text-text-2">{book ? <>About <span className="font-medium text-text">{book}</span></> : " "}</span>
          <Button type="submit" variant="primary" className="h-10 px-4" icon={<ArrowUp size={16} aria-hidden="true" />} disabled={!online || (!answers && !shown.length) || !!quick.busy}>
            {answers ? "Ask" : "Go"}
          </Button>
        </div>
      </form>

      <div aria-live="polite">
        {(quick.problem ?? excel.error) && <Notice tone="error" className="mt-3">{quick.problem ?? excel.error!.message}</Notice>}
        {excel.isSuccess && <Notice tone="ok" className="mt-3">The workbook is in your downloads.</Notice>}
        {lost && <Notice className="mt-3">That was not understood. Try “what if interest falls by 1%”, “show one policy” or “send it to a colleague”.</Notice>}
      </div>

      {!text.trim() && !files.isPending && <Tasks tasks={tasks} also={also} busy={quick.busy ?? (excel.isPending ? "Export to Excel" : null)} online={online} choose={(q) => void choose(q)} />}
      {(!!text.trim() || files.isPending || !questions.length) && <ul className="mt-5 grid min-h-[13.5rem] grid-cols-1 content-start gap-2.5 @2xl/main:grid-cols-2" aria-label="Questions this book can answer">
        {files.isPending && !!workspace && [0, 1, 2, 3].map((i) => <li key={i} className="h-[4.25rem] animate-pulse rounded-xl bg-surface/70" />)}
        {shown.map((q) => {
          const Icon = ICONS[q.deed.is];
          const busy = quick.busy === q.id || (q.deed.is === "excel" && excel.isPending);
          return (
            <li key={q.id}>
              <button
                disabled={!online || (!!quick.busy && !busy)}
                aria-busy={busy || undefined}
                onClick={() => void choose(q)}
                className="group flex h-full min-h-[4.25rem] w-full items-center gap-3 rounded-xl border border-border bg-surface px-3.5 py-2.5 text-left shadow-[var(--shadow-1)] transition enabled:hover:border-accent/60 enabled:hover:shadow-[var(--shadow-2)] disabled:opacity-60"
              >
                <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-accent-soft text-accent">{busy ? <Loader2 size={16} className="animate-spin" /> : <Icon size={16} aria-hidden="true" />}</span>
                <span className="min-w-0 flex-1">
                  <span className="block font-medium text-pretty">{q.text}</span>
                  <span className="type-caption block truncate font-normal text-text-2">{!busy ? q.detail : q.deed.is === "excel" ? "Writing the workbook" : "Checking every input, then it runs"}</span>
                </span>
                <ArrowRight size={15} className="shrink-0 text-text-3 opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" aria-hidden="true" />
              </button>
            </li>
          );
        })}
        {files.isSuccess && !questions.length && (
          <li className="col-span-full">
            <Notice>
              This book has no run file that can be used, so there is nothing to value yet.{" "}
              <button className="font-semibold underline" onClick={() => navigate("workspace")}>Open Books to see why</button>
            </Notice>
          </li>
        )}
      </ul>}
      <AssistantLine status={status} />
    </>
  );
}

const COLUMNS: Task["group"][][] = [["Value", "Change", "Use"], ["Understand"]];

/** What people come for, in plain words. What waits for a run says so and stays where it is. */
function Tasks({ tasks, also, busy, online, choose }: { tasks: Task[]; also: Question[]; busy: string | null; online: boolean; choose: (q: Pick<Question, "id" | "deed">) => void }) {
  return (
    <div className="mt-5 grid grid-cols-1 items-start gap-x-4 gap-y-5 @2xl/main:grid-cols-2">
      {COLUMNS.map((column, last) => <div key={last} className="flex min-w-0 flex-col gap-5">
        {column.map((group) => (
          <section key={group} aria-label={group}>
            <h2 className="type-overline mb-1.5 text-text-2">{group}</h2>
            <ul className="divide-y divide-border overflow-hidden rounded-2xl border border-border bg-surface shadow-[var(--shadow-1)]">
              {tasks.filter((t) => t.group === group).map((t) => {
                const Icon = t.deed ? ICONS[t.deed.is] : ArrowRight;
                const working = busy === t.text;
                return (
                  <li key={t.text}>
                    <button disabled={!t.deed || !online || !!busy} aria-busy={working || undefined} onClick={() => choose({ id: t.text, deed: t.deed! })} className="flex min-h-[3.5rem] w-full items-center gap-3 px-3.5 py-2 text-left enabled:hover:bg-surface-2">
                      <span className={cn("grid size-8 shrink-0 place-items-center rounded-lg", t.deed ? "bg-accent-soft text-accent" : "bg-surface-2 text-text-3")}>{working ? <Loader2 size={15} className="animate-spin" /> : <Icon size={15} aria-hidden="true" />}</span>
                      <span className="min-w-0 flex-1">
                        <span className={cn("block font-medium", !t.deed && "text-text-2")}>{t.text}</span>
                        <span className="type-caption block truncate font-normal text-text-2">{!working ? t.detail : t.deed?.is === "excel" ? "Writing the workbook" : "Checking every input, then it runs"}</span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
        {!!last && also.length > 0 && (
          <section aria-label="Also in this book">
            <h2 className="type-overline mb-1.5 text-text-2">Also in this book</h2>
            <div className="flex flex-col items-start gap-2">
              {also.map((q) => <button key={q.id} disabled={!online || !!busy} aria-busy={busy === q.id || undefined} title={q.detail} onClick={() => choose(q)} className={cn(idea, "text-left")}>{busy === q.id ? "Checking and running…" : q.text}</button>)}
            </div>
          </section>
        )}
      </div>)}
    </div>
  );
}

/** One line on whether questions in plain words can be answered, and how to get there. */
function AssistantLine({ status }: { status: ReturnType<typeof useAssistantStatus> }) {
  if (status === undefined) return <p className="type-small mt-5 min-h-5" />;
  const settings = (label: string) => <button className="font-medium text-accent-text underline-offset-2 hover:underline" onClick={() => navigate("ai")}>{label}</button>;
  return (
    <p className="type-small mt-5 min-h-5 text-text-2">
      {status === null ? <>To ask in your own words, switch on the assistant. {settings("How to do that")}</>
        : !status.available ? <>The assistant is not ready. {settings("Open AI settings")}</>
        : status.mode === "offline" ? <>No AI model is connected, so plain requests work and free conversation does not. {settings("Connect a model, some are free")}</>
        : <>Answered by {status.provider?.model ?? "your model"}{status.provider?.local ? ", on this computer" : ""}. Every figure comes from a run you can open.</>}
    </p>
  );
}

function Newcomer() {
  const client = useQueryClient();
  const { setWorkspace, setOpenRun } = useStudio();
  const quick = useQuickRun();
  const review = useReview((s) => s.show);
  const online = useConnection((s) => s.state === "online");
  const [making, setMaking] = useState<{ is: "idle" } | { is: "book" } | { is: "failed"; why: string }>({ is: "idle" });
  const [linking, setLinking] = useState(false);
  const busy = making.is === "book" || !!quick.busy;
  const start = async () => {
    setMaking({ is: "book" });
    try {
      const id = await makeDemo();
      const outcome = await quick.start(id, "valuation.json", "demo");
      void client.invalidateQueries({ queryKey: ["runs"] });
      if (outcome?.is === "started") {
        setOpenRun(outcome.run);
        navigate("results");
      } else if (outcome?.is === "review") review();
      setWorkspace(id, "valuation.json");
      await client.invalidateQueries({ queryKey: ["workspaces"] });
      setMaking(outcome ? { is: "idle" } : { is: "failed", why: useQuickRun.getState().problem ?? "The first run did not start. Try again." });
    } catch (error) {
      setMaking({ is: "failed", why: error instanceof Error ? error.message : String(error) });
    }
  };
  return (
    <>
      <p className="mt-3 max-w-2xl text-[16px] leading-7 text-text-2">Values a book of life policies and shows where every figure comes from. Start with an invented book, or bring your own.</p>
      <div className="mt-6 grid max-w-4xl grid-cols-1 gap-4 @2xl/main:grid-cols-2">
        <Choice
          strong
          icon={Sparkles}
          title="Try the demo"
          action={quick.busy ? "Checking and running" : busy ? "Making the book" : "Value a demo book"}
          busy={busy}
          disabled={!online}
          onClick={() => void start()}
        >
          200 invented term policies with every assumption filled in. One press makes the book, values it and opens the result.
        </Choice>
        <Choice icon={FileInput} title="Value my own policies" action="Choose my list" disabled={busy || !online} onClick={() => navigate("import")}>
          A list from Excel or CSV. Name the columns as you like: you see how each one is read, then the result.
        </Choice>
      </div>
      <p className="type-small mt-4 max-w-4xl text-text-2">After that, each is one press from here: try a case, change a rate, compare two runs, see why a figure moved, look at one policy, export to Excel, ask the assistant.</p>
      <p className="type-small mt-2 text-text-2">Already have a folder with AVK run files? <button className="text-accent-text underline" disabled={!online} onClick={() => setLinking(true)}>Link it</button>.</p>
      <div aria-live="polite">{making.is === "failed" && <Notice tone="error" className="mt-4 max-w-4xl">{making.why}</Notice>}</div>
      {linking && <Suspense fallback={null}><LinkDialog open onClose={() => setLinking(false)} /></Suspense>}
    </>
  );
}

function Choice({ icon: Icon, title, children, action, strong, busy, disabled, onClick }: { icon: LucideIcon; title: string; children: string; action: string; strong?: boolean; busy?: boolean; disabled?: boolean; onClick: () => void }) {
  return (
    <section className={cn("flex flex-col items-start rounded-2xl border bg-surface p-5 shadow-[var(--shadow-1)]", strong ? "border-accent/50" : "border-border")}>
      <Icon size={22} className="text-accent" aria-hidden="true" />
      <h2 className="type-title mt-3">{title}</h2>
      <p className="mt-1 mb-5 flex-1 text-text-2">{children}</p>
      <Button variant={strong ? "primary" : "secondary"} className="h-10 px-4" busy={busy} disabled={disabled} onClick={onClick}>{action}</Button>
    </section>
  );
}

function Recent({ runs, loading, name, another }: { another: () => void; runs: RunMeta[]; loading: boolean; name: (workspace: string) => string | undefined }) {
  const { setOpenRun, setWorkspace, workspace } = useStudio();
  return (
    <section aria-label="Recent runs" className="min-w-0 @5xl/main:pt-[4.6rem]">
      <h2 className="type-overline mb-2 text-text-2">Recent runs</h2>
      <ul className="divide-y divide-border overflow-hidden rounded-2xl border border-border bg-surface shadow-[var(--shadow-1)]">
        {loading && [0, 1, 2].map((i) => <li key={i} className="h-[3.75rem] animate-pulse bg-surface-2/60" />)}
        {!loading && !runs.length && <li className="type-small p-4 text-text-2">Your runs will be listed here. Choose a question to start the first one.</li>}
        {runs.slice(0, 6).map((r) => (
          <li key={r.id}>
            <button
              className="flex w-full items-center gap-2 px-4 py-2.5 text-left hover:bg-surface-2"
              onClick={() => {
                if (r.workspace !== workspace) setWorkspace(r.workspace);
                setOpenRun(r.id);
                navigate("results");
              }}
            >
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium" title={r.label}>{r.label}</span>
                <span className="type-caption block truncate font-normal text-text-2">{[name(r.workspace) ?? r.products.map(productLabel).join(", "), runTypeLabel(r.run_type), fmtTime(r.created)].join(" · ")}</span>
              </span>
              {r.status !== "completed" && <StatusChip status={r.status} />}
            </button>
          </li>
        ))}
      </ul>
      {runs.length > 6 && <button className="type-small mt-2 font-medium text-accent-text hover:underline" onClick={() => navigate("results")}>All {runs.length} runs</button>}
      <Button className="mt-4 w-full" icon={<FolderOpen size={15} aria-hidden="true" />} onClick={another}>Add another book</Button>
    </section>
  );
}
