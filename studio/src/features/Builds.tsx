import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Ban, Blocks, Check, CheckCircle2, CircleDashed, FileCode2, Loader2, MessageCircleQuestion, PackageCheck, Tag, Trash2, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { act, eventsOf, progressOf, STAGES, startBuild, useBuild, useBuildDiff, useBuilds, type Build, type BuildSummary, type Progress } from "@/api/builds";
import { useAssistantStatus } from "@/api/assistant";
import { confirmed } from "@/components/confirm";
import { Prose } from "@/components/Prose";
import { Button, Card, Empty, Field, inputClass, Notice, PageHeader, Spinner, Unread } from "@/components/ui";
import { cn, fmtTime } from "@/lib/format";
import { statusOf, TONE_CLASS } from "@/lib/status";
import { navigate } from "@/shell/router";

const EXAMPLES = [
  "A term product whose sum assured falls evenly to zero over the term",
  "Term cover that pays back every premium at the end",
  "Whole life cover with premiums for 20 years",
];
const put = (id: string) => `builds/${id}/discarded`;
const name = (b: BuildSummary) => b.title || b.brief || "New product";

export function BuildsScreen() {
  const status = useAssistantStatus();
  const here = !!status && !!status.builder?.available;
  const builds = useBuilds(here);
  const [open, setOpen] = useState<string | null>(null);
  const list = builds.data ?? [];
  if (open) return <BuildView key={open} id={open} known={list.find((b) => b.build_id === open)} back={() => setOpen(null)} />;
  return (
    <div className="flex flex-col gap-5">
      <PageHeader title="New products" subtitle="Describe a product, a feature or a reserving basis. It is written and checked, and its label says by whom. You use it only if you are satisfied." />
      {status === undefined ? <Spinner label="Asking whether products can be built here" /> : !here ? (
        <Card>
          <Empty icon={<Blocks size={30} />} title="Building needs the assistant and a capable model" action={<Button variant="primary" onClick={() => navigate("ai")}>Open AI settings</Button>}>
            {status?.builder?.reason || "Switch the assistant on and choose a model. Products can also be written by hand: the documentation has a tutorial."}
          </Empty>
        </Card>
      ) : (
        <>
          <Request onStarted={setOpen} />
          <section>
            <h2 className="type-subhead mb-2">Your products</h2>
            {builds.isPending && <Spinner label="Loading the products" />}
            {builds.error && !builds.data && <Unread what="The products" error={builds.error} retry={builds.refetch} busy={builds.isFetching} />}
            {builds.isSuccess && !list.length && <p className="text-text-2">None yet. What you describe above appears here while it is being built.</p>}
            <ul className="grid grid-cols-1 gap-3 @2xl/main:grid-cols-2 @5xl/main:grid-cols-3">
              {list.map((b) => (
                <li key={b.build_id}>
                  <button onClick={() => setOpen(b.build_id)} className="flex h-full w-full flex-col gap-2 rounded-xl border border-border bg-surface p-4 text-left shadow-[var(--shadow-1)] hover:border-accent/60 hover:shadow-[var(--shadow-2)]">
                    <span className="line-clamp-2 font-semibold">{name(b)}</span>
                    {b.title && b.brief && <span className="type-small line-clamp-2 text-text-2">{b.brief}</span>}
                    <span className="mt-auto flex items-center gap-2 pt-1"><State progress={progressOf(b)} />{b.updated_at && <span className="type-caption truncate font-normal text-text-2">{fmtTime(b.updated_at)}</span>}</span>
                    {b.label && <span className={cn("type-caption font-normal", b.label.tone === "warn" ? "text-warn" : "text-text-2")}>{b.label.headline}</span>}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        </>
      )}
    </div>
  );
}

const LOOK = {
  working: { icon: Loader2, tone: "live" },
  waiting: { icon: MessageCircleQuestion, tone: "warn" },
  ready: { icon: CheckCircle2, tone: "info" },
  "in use": { icon: PackageCheck, tone: "ok" },
  failed: { icon: XCircle, tone: "bad" },
  stopped: { icon: Ban, tone: "neutral" },
  discarded: { icon: Trash2, tone: "neutral" },
} as const;

function State({ progress }: { progress: Progress }) {
  const { icon: Icon, tone } = LOOK[progress.is];
  return <span className={cn("type-caption font-sans tracking-normal inline-flex min-h-6 shrink-0 items-center gap-1.5 rounded-full px-2.5", TONE_CLASS[tone])}><Icon size={12} className={progress.is === "working" ? "animate-spin" : undefined} aria-hidden="true" />{progress.label}</span>;
}

function Request({ onStarted }: { onStarted: (id: string) => void }) {
  const client = useQueryClient();
  const [brief, setBrief] = useState("");
  const start = useMutation({
    mutationFn: () => startBuild(brief.trim()),
    onSuccess: ({ build_id }) => {
      void client.invalidateQueries({ queryKey: ["builds"] });
      onStarted(build_id);
    },
  });
  return (
    <Card>
      <form onSubmit={(event) => { event.preventDefault(); if (brief.trim()) start.mutate(); }}>
        <Field label={<span className="type-subhead text-text">What should the product do?</span>} hint="Say what it pays, when, and how it is paid for. You are asked only what would change the model.">
          <textarea rows={3} value={brief} onChange={(e) => setBrief(e.target.value)} className={cn(inputClass, "mt-1 h-auto resize-y py-2 leading-6")} placeholder={`For example: ${EXAMPLES[0].charAt(0).toLowerCase()}${EXAMPLES[0].slice(1)}`} />
        </Field>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button type="submit" variant="primary" className="h-10 px-4" disabled={!brief.trim()} busy={start.isPending}>Build it</Button>
          {EXAMPLES.map((text) => <button key={text} type="button" onClick={() => setBrief(text)} className="type-small rounded-2xl border border-border px-3 py-1.5 text-left font-medium text-accent-text hover:border-accent/60 hover:bg-accent-soft">{text}</button>)}
        </div>
        {start.error && <Notice tone="error" className="mt-3">{start.error.message}</Notice>}
      </form>
    </Card>
  );
}

function BuildView({ id, known, back }: { id: string; known?: BuildSummary; back: () => void }) {
  const client = useQueryClient();
  const build = useBuild(id);
  const progress = build.data && progressOf(build.data);
  const working = progress?.is === "working";
  const [words, setWords] = useState("");
  const [changing, setChanging] = useState(false);
  const refresh = () => {
    void client.invalidateQueries({ queryKey: ["build", id] });
    void client.invalidateQueries({ queryKey: ["builds"] });
  };
  useEffect(() => {
    if (!working || typeof EventSource === "undefined") return;
    const source = new EventSource(eventsOf(id));
    const news = () => void client.invalidateQueries({ queryKey: ["build", id] });
    for (const event of ["stage", "file", "check", "ready"]) source.addEventListener(event, news);
    // The builder ends the stream when it is done; polling covers a stream that broke.
    source.addEventListener("ready", () => source.close());
    source.onerror = () => source.close();
    return () => source.close();
  }, [id, working, client]);
  const does = useMutation({
    mutationFn: ({ what, text }: { what: "enable" | "discard" | "revise"; text?: string }) => act(id, what, text),
    onSuccess: (_, { what }) => {
      if (what === "discard") back();
      if (what === "enable") for (const key of ["catalog", "workspaces"]) void client.invalidateQueries({ queryKey: [key] });
      setChanging(false);
      setWords("");
    },
    onSettled: refresh,
  });
  if (!build.data || !progress) return build.error ? <Unread what="This product" error={build.error} retry={build.refetch} busy={build.isFetching}><Button size="sm" onClick={back}>All products</Button></Unread> : <Spinner label="Opening the product" />;
  // One build on its own may leave out what the list already said about it.
  const b = { ...known, ...build.data };
  const failed = b.checks.filter((c) => statusOf(c.status).tone === "bad");
  const askDiscard = async () => {
    if (await confirmed({ title: `Discard ${b.title ? `“${b.title}”` : "this product"}?`, body: `You can no longer run it. ${b.files.length ? `Its files are not deleted: they move to the folder ${put(id)}, beside your books and runs.` : "Nothing was written for it yet."} Runs made with it stay, but cannot be repeated.`, action: "Discard", danger: true })) does.mutate({ what: "discard" });
  };
  return (
    <div className="flex flex-col gap-4">
      <button onClick={back} className="type-small inline-flex w-fit items-center gap-1.5 font-medium text-accent-text hover:underline"><ArrowLeft size={14} aria-hidden="true" /> All products</button>
      <PageHeader
        title={<span className="inline-flex flex-wrap items-center gap-x-3 gap-y-1">{b.title || "New product"} <State progress={progress} /></span>}
        subtitle={b.brief}
        actions={
          <>
            {progress.is !== "discarded" && <Button variant="ghost" icon={<Trash2 size={14} />} disabled={does.isPending} onClick={() => void askDiscard()}>Discard</Button>}
            {!working && progress.is !== "waiting" && progress.is !== "discarded" && <Button disabled={does.isPending} onClick={() => setChanging(!changing)} aria-expanded={changing}>Ask for a change</Button>}
            {progress.is === "ready" && <Button variant="primary" icon={<PackageCheck size={15} />} title="Adds it to the products you can run" busy={does.isPending && does.variables.what === "enable"} onClick={() => does.mutate({ what: "enable" })}>Use this product</Button>}
          </>
        }
      />
      {b.label && <Label label={b.label} />}
      {does.error && <Notice tone="error"><div role="alert">{does.error.message}</div></Notice>}
      {progress.is === "discarded" && <Notice>This product was discarded. {b.files.length ? <>Its files are in the folder <span className="identifier">{put(id)}</span>, beside your books and runs.</> : "Nothing was written for it."}</Notice>}
      {progress.is === "stopped" && b.detail && <Notice>{b.detail}</Notice>}
      {progress.is === "in use" && <Notice tone="ok">You can run this product. Its example book is on the Books page, with invented policies and assumptions. <button className="underline" onClick={() => navigate("workspace")}>Open Books</button></Notice>}
      {progress.is === "failed" && !changing && <Notice tone="error">The build stopped because it could not make {failed.length ? `“${failed[0].name}” pass` : "it work"}. Nothing was added to your products. Press Ask for a change to say what to do differently.{b.detail ? ` ${b.detail}` : ""}</Notice>}
      {changing && (
        <Card title="What should be different?">
          <form onSubmit={(event) => { event.preventDefault(); if (words.trim()) does.mutate({ what: "revise", text: words.trim() }); }}>
            <textarea aria-label="What should be different?" autoFocus rows={2} value={words} onChange={(e) => setWords(e.target.value)} className={cn(inputClass, "h-auto resize-y py-2 leading-6")} placeholder="For example: the sum assured should fall each year, not each month" />
            <div className="mt-3 flex gap-2"><Button type="submit" variant="primary" disabled={!words.trim()} busy={does.isPending}>Build again</Button><Button type="button" variant="ghost" onClick={() => setChanging(false)}>Cancel</Button></div>
          </form>
        </Card>
      )}
      {progress.is === "waiting" && <Questions asked={b.questions ?? []} busy={does.isPending} answer={(text) => does.mutate({ what: "revise", text })} />}
      {working && <Steps progress={progress} />}
      {progress.is !== "waiting" && <div className="grid grid-cols-1 items-start gap-4 @5xl/main:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <Card title="What it is">
          {b.report_md ? <Prose text={b.report_md.replace(/^#\s.*\n/, "")} className="max-w-[70ch]" /> : <p className="text-text-2">{working ? "The report is written once the checks are done." : "This build left no report."}</p>}
        </Card>
        <div className="flex min-w-0 flex-col gap-4">
          <Checks build={b} working={working} />
          <Files id={id} files={b.files} />
        </div>
      </div>}
    </div>
  );
}

/** What was checked, by whom and when. It stays with the product, whatever it says. */
function Label({ label }: { label: NonNullable<BuildSummary["label"]> }) {
  return (
    <section aria-label="Label of this product" className={cn("flex gap-3 rounded-xl border px-4 py-3", label.tone === "ok" ? "border-pos/30 bg-pos-soft" : label.tone === "warn" ? "border-warn/30 bg-warn-soft" : "border-border bg-surface")}>
      <Tag size={18} className={cn("mt-0.5 shrink-0", label.tone === "ok" ? "text-pos" : label.tone === "warn" ? "text-warn" : "text-text-2")} aria-hidden="true" />
      <div className="min-w-0 max-w-[80ch]">
        <h2 className="font-semibold">{label.headline}</h2>
        {label.lines.map((line) => <p key={line} className="type-small break-words text-text-2">{line}</p>)}
      </div>
    </section>
  );
}

/** What the builder must know before it writes anything. */
function Questions({ asked, busy, answer }: { asked: NonNullable<Build["questions"]>; busy: boolean; answer: (text: string) => void }) {
  const [said, setSaid] = useState<Record<number, string>>({});
  const own = asked.some((_, i) => said[i]?.trim());
  const text = asked.map((q, i) => `${i + 1}. ${said[i]?.trim() || `The usual answer: ${q.usual}`}`).join("\n");
  return (
    <Card title={asked.length === 1 ? "One question before it is written" : `${asked.length} questions before it is written`} subtitle="Leave one empty to take the usual answer">
      <form className="flex flex-col gap-4" onSubmit={(event) => { event.preventDefault(); answer(text); }}>
        {asked.map((q, i) => (
          <Field key={q.question} label={<span className="font-medium text-text">{q.question}</span>} hint={q.why}>
            <textarea rows={2} autoFocus={i === 0} value={said[i] ?? ""} onChange={(e) => setSaid({ ...said, [i]: e.target.value })} className={cn(inputClass, "mt-1 h-auto resize-y py-2 leading-6")} placeholder={`Usual: ${q.usual}`} />
          </Field>
        ))}
        <div><Button type="submit" variant="primary" busy={busy}>{own ? "Build it" : "Build it with the usual answers"}</Button></div>
      </form>
    </Card>
  );
}

function Steps({ progress }: { progress: Progress }) {
  return (
    <Card title={progress.label} subtitle="This takes some minutes. You can leave this page; it goes on.">
      <ol className="grid grid-cols-1 gap-x-4 gap-y-2.5 @2xl/main:grid-cols-3">
        {STAGES.map(([id, label], i) => (
          <li key={id} aria-current={i === progress.at ? "step" : undefined} className={cn("flex items-center gap-2.5", i > progress.at && "text-text-3", i === progress.at && "font-semibold")}>
            <span className={cn("grid size-6 shrink-0 place-items-center rounded-full text-[11px] font-semibold", i < progress.at ? "bg-pos-soft text-pos" : i === progress.at ? "bg-accent text-on-accent" : "bg-surface-2 text-text-2")}>
              {i < progress.at ? <Check size={13} aria-label="Done" /> : i === progress.at ? <Loader2 size={13} className="animate-spin" aria-label="Under way" /> : i + 1}
            </span>
            {label}
          </li>
        ))}
      </ol>
    </Card>
  );
}

function Checks({ build, working }: { build: Build; working: boolean }) {
  const passed = build.checks.filter((c) => statusOf(c.status).tone === "ok").length;
  return (
    <Card title="Checks" subtitle={build.checks.length ? `${passed} of ${build.checks.length} passed` : undefined} padded={false}>
      {!build.checks.length && <p className="p-4 text-text-2">{working ? "They start once it is written." : "No check was made."}</p>}
      <ul className="divide-y divide-grid">
        {build.checks.map((c) => {
          const { icon: Icon, tone, label } = statusOf(c.status);
          return (
            <li key={c.name} className="flex gap-2.5 px-4 py-2.5">
              {tone === "neutral" ? <CircleDashed size={16} className="mt-0.5 shrink-0 text-text-3" aria-label={label} /> : <Icon size={16} className={cn("mt-0.5 shrink-0", tone === "ok" ? "text-pos" : tone === "bad" ? "text-neg" : "text-warn")} aria-label={label} />}
              <span className="min-w-0"><span className="block font-medium">{c.name}</span>{c.detail && <span className="type-small block break-words text-text-2">{c.detail}</span>}</span>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

function Files({ id, files }: { id: string; files: Build["files"] }) {
  const [open, setOpen] = useState(false);
  const diff = useBuildDiff(id, open);
  if (!files.length) return null;
  return (
    <Card title="Files" subtitle="In your own folder. AVK itself is never changed" padded={false} actions={<Button size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide the lines" : "Show the lines"}</Button>}>
      <ul className="divide-y divide-grid">
        {files.map((f) => (
          <li key={f.path} className="flex items-center gap-2.5 px-4 py-2">
            <FileCode2 size={15} className="shrink-0 text-text-3" aria-hidden="true" />
            <span className="type-small min-w-0 flex-1 truncate" title={f.path}>{f.path}</span>
            <span className="type-caption shrink-0 tabular-nums text-text-2" aria-label={`${f.added} lines added, ${f.removed} removed`}>+{f.added}{f.removed > 0 && ` −${f.removed}`}</span>
          </li>
        ))}
      </ul>
      {open && (diff.error ? <Notice tone="error" className="m-3">{diff.error.message}</Notice> : !diff.data ? <Spinner label="Reading the lines" /> : (
        <pre className="scroll-thin max-h-[32rem] overflow-auto border-t border-border py-2 font-mono text-[12px] leading-[18px]">
          {diff.data.split("\n").map((line, i) => <div key={i} className={cn("px-4 whitespace-pre", /^\+(?!\+\+)/.test(line) && "bg-pos-soft", /^-(?!--)/.test(line) && "bg-neg-soft", /^(@@|---|\+\+\+)/.test(line) && "text-text-3")}>{line || " "}</div>)}
        </pre>
      ))}
    </Card>
  );
}
