import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, CircleDashed, Cloud, ExternalLink, Laptop, Loader2, MessageSquareText, ShieldCheck, SquareTerminal, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { acceptTool, forgetProvider, giveJobs, saveProvider, testProvider, tryTask, useAssistantStatus, useJobs, useProviders, type Job, type Jobs, type Provider, type SmallTask } from "@/api/assistant";
import { confirmed } from "@/components/confirm";
import { Button, Card, Chip, Field, Input, Notice, PageHeader, Select, Spinner, Unread } from "@/components/ui";
import { cn } from "@/lib/format";
import { useAssistant } from "@/store/assistant";

const local = (p: Provider) => p.kind === "local";
const tool = (p: Provider) => p.kind === "tool";
/** The part of an address that a saved key belongs to. */
const site = (address: string | null) => /^https?:\/\/([^/?#\s]+)/i.exec((address ?? "").trim())?.[0].toLowerCase() ?? "";
const free = (p: Provider) => local(p) || p.models.some((m) => m.free);

/** Free and local ones first, as nobody should need a card to try it. */
export function groups(all: Provider[]) {
  const providers = all.filter((p) => !tool(p));
  return [
    { title: "On this computer", detail: "Free. Nothing you ask leaves this computer. The model has to be installed first.", items: providers.filter(local) },
    { title: "A tool you already use", detail: "A program on this computer. AVK sends it a question and takes its answer.", items: all.filter(tool) },
    { title: "Free to start", detail: "An online service with at least one free model. You need a key from its site.", items: providers.filter((p) => !local(p) && free(p)) },
    { title: "Paid by use", detail: "An online service that bills your own account with it. You need a key from its site.", items: providers.filter((p) => !free(p) && p.models.length > 0) },
    { title: "Any other service", detail: "For a service or a company gateway that is not listed. You need its address.", items: providers.filter((p) => !local(p) && !p.models.length) },
  ].filter((g) => g.items.length);
}

const found = (t: NonNullable<Provider["tool"]>) => (t.download ? "AVK can download it" : t.installed ? "Found on this computer" : "Not found on this computer");

export function AiSettingsScreen() {
  const status = useAssistantStatus();
  const providers = useProviders(!!status);
  const [chosen, setChosen] = useState<string | null>(null);
  const list = providers.data ?? [];
  const active = list.find((p) => p.id === status?.provider?.id);
  const open = list.find((p) => p.id === chosen) ?? active ?? null;
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="AI settings" subtitle="The assistant answers with the model you choose here. The figures always come from your runs, never from the model." />
      {status === undefined ? <Spinner label="Asking whether the assistant is here" /> : status === null ? <HowToSwitchOn /> : (
        <>
          <div className={cn("flex flex-wrap items-center gap-3 rounded-xl border px-4 py-3", status.provider ? "border-pos/30 bg-pos-soft" : "border-border bg-surface")} role="status">
            {status.provider ? <Check size={18} className="text-pos" aria-hidden="true" /> : <MessageSquareText size={18} className="text-text-2" aria-hidden="true" />}
            <p className="min-w-60 flex-1">
              {status.provider ? <><strong className="font-semibold">{status.provider.model || status.provider.label}</strong>{status.provider.model && ` from ${status.provider.label}`} answers your questions.</> : <><strong className="font-semibold">No model is connected.</strong> Plain requests such as “compare the last two runs” still work. Connect a model to talk freely.</>}
            </p>
            <Button size="sm" onClick={() => useAssistant.getState().show()}>Ask something</Button>
          </div>
          <WhoDoesWhat />
          {providers.isPending && <Spinner label="Loading the choices" />}
          {providers.error && !providers.data && <Unread what="The list of models" error={providers.error} retry={providers.refetch} busy={providers.isFetching} />}
          {list.length > 0 && (
            <div className="grid grid-cols-1 items-start gap-5 @3xl/main:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
              <div className="flex flex-col gap-5">
                {groups(list).map((g) => (
                  <section key={g.title}>
                    <h2 className="type-subhead">{g.title}</h2>
                    <p className="type-small mb-2 text-text-2">{g.detail}</p>
                    <ul className="grid grid-cols-1 gap-2">
                      {g.items.map((p) => (
                        <li key={p.id}>
                          <button
                            aria-pressed={open?.id === p.id}
                            onClick={() => {
                              setChosen(p.id);
                              requestAnimationFrame(() => document.getElementById("connect")?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
                            }}
                            className={cn("flex w-full items-center gap-3 rounded-xl border bg-surface px-3.5 py-3 text-left shadow-[var(--shadow-1)] hover:border-accent/60", open?.id === p.id ? "border-accent ring-1 ring-accent" : "border-border")}
                          >
                            <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-accent-soft text-accent">{tool(p) ? <SquareTerminal size={17} aria-hidden="true" /> : local(p) ? <Laptop size={17} aria-hidden="true" /> : <Cloud size={17} aria-hidden="true" />}</span>
                            <span className="min-w-0 flex-1">
                              <span className="block truncate font-semibold">{p.label}</span>
                              <span className="type-caption block truncate font-normal text-text-2">{p.tool ? found(p.tool) : p.models.length ? p.models.slice(0, 3).map((m) => m.label).join(", ") + (p.models.length > 3 ? ` and ${p.models.length - 3} more` : "") : local(p) ? "Not found running" : "Any address that speaks the OpenAI format"}</span>
                            </span>
                            {p.problem ? <Chip tone="warn">Look at it</Chip> : p.id === active?.id ? <Chip tone="ok"><Check size={12} aria-hidden="true" /> In use</Chip> : p.configured && <Chip>Connected</Chip>}
                          </button>
                        </li>
                      ))}
                    </ul>
                  </section>
                ))}
              </div>
              <div id="connect" className="@3xl/main:sticky @3xl/main:top-0">
                {open ? <Connect key={open.id} provider={open} current={open.id === active?.id ? status.provider?.model ?? "" : ""} /> : <Card title="Which one to choose"><p className="text-text-2">If you are not sure, take a free one. You can change it at any time.</p></Card>}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

/** One AI may do everything; a second one is always the person's choice. */
function WhoDoesWhat() {
  const client = useQueryClient();
  const jobs = useJobs(true);
  const give = useMutation({ mutationFn: giveJobs, onSettled: () => client.invalidateQueries({ queryKey: ["assistant"] }) });
  const held = jobs.data;
  if (!held?.choices.length) return null;
  const now: Jobs = give.isPending ? give.variables : held;
  const others = held.choices.filter((c) => c.id !== now.write && (!c.not_for?.check || now.check.includes(c.id)));
  const refused = [...new Set(held.choices.flatMap((c) => Object.values(c.not_for ?? {})))];
  const change = (some: Partial<Jobs>) => {
    const next = { ...now, ...some };
    const check = next.check.filter((id) => id !== next.write);
    give.mutate({ ...next, check, second: next.second === "others" && !check.length ? "fresh" : next.second });
  };
  const pick = (job: Exclude<Job, "check">) => <Select value={now[job]} onChange={(id) => change({ [job]: id })} options={[...(now[job] ? [] : [["", "Nobody yet"] as [string, string]]), ...held.choices.filter((c) => !c.not_for?.[job] || now[job] === c.id).map((c): [string, string] => [c.id, c.label])]} />;
  return (
    <Card title="Who does what" subtitle="One AI can do all of it. AVK's own checks always run and need no AI.">
      <div className="grid grid-cols-1 gap-x-4 gap-y-3 @2xl/main:grid-cols-3">
        <Field label="Answers your questions">{pick("explain")}</Field>
        <Field label="Writes new products">{pick("write")}</Field>
        <Field label="Works the figures out again" hint={others.length ? undefined : "Connect a second AI to choose another one here."}>
          <Select value={now.second} onChange={(second) => change({ second: second as Jobs["second"], ...(second === "others" && !now.check.length ? { check: [others[0].id] } : {}) })} options={[["fresh", "The same AI, in a fresh conversation"], ...(others.length ? [["others", others.length > 1 ? "Other AIs" : others[0].label] as [string, string]] : []), ["none", "Nobody"]]} />
        </Field>
      </div>
      {now.second === "others" && others.length > 1 && (
        <fieldset className="mt-3 flex flex-wrap gap-x-5 gap-y-2">
          <legend className="type-caption mb-1 text-text-2">Which other AIs</legend>
          {others.map((c) => (
            <label key={c.id} className="type-small flex items-center gap-2">
              <input type="checkbox" className="size-4 accent-[var(--accent)]" checked={now.check.includes(c.id)} disabled={now.check.length === 1 && now.check[0] === c.id} onChange={(e) => change({ check: e.target.checked ? [...now.check, c.id] : now.check.filter((id) => id !== c.id) })} />
              {c.label}
            </label>
          ))}
        </fieldset>
      )}
      <p className="type-small mt-3 text-text-2">Whoever works the figures out again never sees the formulas. You can use a product whatever comes of it: its label says what was checked, by whom and when.</p>
      {refused.length > 0 && <ul className="type-small mt-2 flex flex-col gap-1 text-text-2">{refused.map((why) => <li key={why}>{why}</li>)}</ul>}
      {give.error && <Notice tone="error" className="mt-3">{give.error.message}</Notice>}
    </Card>
  );
}

function Connect({ provider: p, current }: { provider: Provider; current: string }) {
  const client = useQueryClient();
  const known = p.models.find((m) => m.id === current || m.label === current)?.id;
  const [model, setModel] = useState(known ?? p.models.find((m) => m.tools && m.free)?.id ?? p.models[0]?.id ?? "");
  const [key, setKey] = useState("");
  const [address, setAddress] = useState(p.base_url ?? "");
  const [policies, setPolicies] = useState(!!p.policies);
  const [minutes, setMinutes] = useState(String(p.minutes ?? 20));
  const [dollars, setDollars] = useState(String(p.dollars ?? 10));
  const addressed = p.kind !== "anthropic" && !tool(p);
  const own = p.id === "custom" || p.id === "azure"; // no address and no models but the person's own
  const name = p.id === "custom" ? "another address" : p.label;
  const moved = !!p.base_url && site(address) !== site(p.base_url);
  const kept = !moved && (p.key_saved ?? (p.needs_key && p.configured)); // a key is held for this address
  const keyed = p.needs_key || p.id === "custom" || tool(p);
  const picked = p.models.find((m) => m.id === model);
  const again = () => client.invalidateQueries({ queryKey: ["assistant"] });
  const save = useMutation({
    mutationFn: async () => {
      await saveProvider(p.id, { model, ...(addressed && address.trim() !== (p.base_url ?? "") ? { base_url: address.trim() } : {}), ...(key.trim() ? { api_key: key.trim() } : {}), ...(policies !== !!p.policies ? { policies } : {}), ...(p.minutes && (Number(minutes) !== p.minutes || Number(dollars) !== p.dollars) ? { minutes: Number(minutes), dollars: Number(dollars) } : {}) });
      setKey(""); // it is with the assistant now; the page does not keep it
      return testProvider(p.id);
    },
    onSuccess: ({ ok, tasks }) => { if (ok && tasks) void trial.run(tasks.filter((t) => t.ok === null), tasks); },
    onSettled: again,
  });
  const trial = useTrial(p, again);
  const forget = useMutation({ mutationFn: () => forgetProvider(p.id), onSuccess: async () => {
    save.reset();
    setKey("");
    await again();
    const now = client.getQueryData<Provider[]>(["assistant", "providers"])?.find((x) => x.id === p.id);
    setAddress(now?.base_url ?? ""); // back to its own address and model, or to none
    setModel(now?.models[0]?.id ?? "");
  } });
  const askForget = async () => {
    if (await confirmed({ title: `Remove ${name}?`, body: tool(p) ? "AVK forgets it, and a key you saved for it. The tool itself stays on this computer." : "Its key and address are deleted from this computer. The key itself stays valid until you delete it on the provider's site.", action: "Remove", danger: true })) forget.mutate();
  };
  const problem = save.error ?? forget.error;
  const missing = !!p.tool && !p.tool.installed; // for a download it is npx that has to be here
  const limited = Number(minutes) > 0 && Number(dollars) > 0;
  const ready = !missing && limited && (!!model.trim() || tool(p)) && (!p.needs_key || kept || !!key.trim()) && (p.kind !== "openai_compatible" || !!address.trim());
  return (
    <Card title={`Connect ${name}`} actions={p.help_url && <a href={p.help_url} target="_blank" rel="noreferrer" className="type-small inline-flex items-center gap-1 font-medium text-accent-text hover:underline">{p.needs_key ? "Get a key" : "Its site"} <ExternalLink size={13} aria-hidden="true" /></a>}>
      <form className="flex flex-col gap-4" onSubmit={(event) => { event.preventDefault(); if (ready && !save.isPending) save.mutate(); }}>
        {addressed && own && (
          <Field label="Address" hint="It usually ends in /v1"><Input type="url" value={address} spellCheck={false} placeholder="https://example.com/v1" onChange={(e) => setAddress(e.target.value)} /></Field>
        )}
        {keyed && (
          <Field label={kept ? "New key" : tool(p) && !p.needs_key ? "Key (optional)" : "Key"} hint={<span aria-live="polite">{[
            kept ? `A key is saved for this ${tool(p) ? "tool" : "address"}. Leave this empty to keep it.`
              : moved ? `This is a new address. Paste its key${p.needs_key ? "" : ", or leave this empty if it needs none"}.`
              : p.needs_key ? "Paste the key from the provider's site. It is stored on this computer and is never shown again."
              : tool(p) ? "Leave this empty if the tool needs none from AVK. A key is stored on this computer and is never shown again."
              : "No key is saved. Leave this empty if the service needs none. A key is stored on this computer and is never shown again.",
            tool(p) ? "" : "A key is only used for the address it was saved for.",
          ].join(" ")}</span>}>
            <Input type="password" value={key} autoComplete="off" spellCheck={false} placeholder={kept ? "••••••••••••" : ""} onChange={(e) => setKey(e.target.value)} />
          </Field>
        )}
        {p.models.length > (own ? 1 : 0) && !moved ? (
          <Field label="Model" hint={picked && !picked.tools ? "This model cannot use tools, so its answers are slower and simpler." : undefined}>
            <Select value={model} onChange={setModel} options={[...(tool(p) ? [["", "The tool's own choice"] as [string, string]] : []), ...[...p.models].sort((a, b) => Number(b.free) - Number(a.free)).map((m): [string, string] => [m.id, `${m.label}${m.free && !local(p) ? " · free" : ""}`])]} />
          </Field>
        ) : (
          <Field label="Model" hint={local(p) && !moved ? "Nothing answered on this computer. Start the program, then reload this page, or type the model's name." : tool(p) ? "Leave this empty for the tool's own choice." : "The name the service uses for the model"}>
            <Input value={model} spellCheck={false} onChange={(e) => setModel(e.target.value)} />
          </Field>
        )}
        {addressed && !own && (
          <details>
            <summary className="type-small">Another address</summary>
            <Field label="Address" className="mt-2" hint={moved && keyed && !key.trim() ? "Paste the key for this address above." : undefined}><Input type="url" value={address} spellCheck={false} onChange={(e) => setAddress(e.target.value)} /></Field>
          </details>
        )}
        {!!p.minutes && (
          <details>
            <summary className="type-small">Limits</summary>
            <div className="mt-2 grid grid-cols-2 gap-3">
              <Field label="Minutes for one answer"><Input type="number" min="0.1" step="any" value={minutes} onChange={(e) => setMinutes(e.target.value)} /></Field>
              <Field label="US dollars for one job" hint="Holds where the service or tool says what it costs."><Input type="number" min="0.1" step="any" value={dollars} onChange={(e) => setDollars(e.target.value)} /></Field>
            </div>
          </details>
        )}
        <div className="type-small flex gap-2.5 rounded-lg bg-surface-2 px-3 py-2.5 text-text-2">
          <ShieldCheck size={16} className="mt-0.5 shrink-0 text-accent" aria-hidden="true" />
          {tool(p) ? <ul className="flex flex-col gap-1.5">{p.notice?.map((line) => <li key={line}>{line}</li>)}</ul>
            : local(p) ? <p><strong className="font-semibold text-text">Nothing leaves this computer</strong> while the address above is one of its own.</p>
            : <p><strong className="font-semibold text-text">What leaves this computer:</strong> your questions, and whatever the assistant reads to answer them. That can include results and assumptions. It goes to {p.id === "custom" ? "the address above" : p.label} under your own agreement with them. For data that must stay here, use a model on this computer.</p>}
        </div>
        {!local(p) && (
          <label className="type-small flex items-start gap-2.5">
            <input type="checkbox" className="mt-0.5 size-4 accent-[var(--accent)]" checked={policies} onChange={(e) => setPolicies(e.target.checked)} />
            <span><span className="font-medium">Also send rows of single policies.</span> <span className="text-text-2">Without this, the assistant shows them to you and leaves them out of what it sends.</span></span>
          </label>
        )}
        {missing && <Notice tone="warn">{p.tool!.download ? "The download needs Node.js 22 or later, which brings npx. Install it" : `The program ${p.tool!.program} is not on this computer. Install it`}, then reload this page.</Notice>}
        <div aria-live="polite">
          {p.problem && !save.data && <Notice tone="warn">{p.problem}</Notice>}
          {problem && <Notice tone="error">{problem.message}</Notice>}
          {save.data && <Notice tone={save.data.ok ? "ok" : "error"}>{save.data.message}{save.data.ok && save.data.latency_ms ? ` It took ${(save.data.latency_ms / 1000).toFixed(1)} s.` : ""}</Notice>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" disabled={!ready || !!trial.at} busy={save.isPending}>{save.isPending ? "Testing" : p.tool?.download && !p.configured ? "Agree, download and test" : tool(p) && !p.configured ? "Agree and test" : "Save and test"}</Button>
          {p.configured && <Button type="button" variant="ghost" busy={forget.isPending} onClick={() => void askForget()}>Remove</Button>}
        </div>
      </form>
      {p.configured && !p.problem && !save.isPending && <Trial name={name} trial={trial} accept={() => acceptTool(p.id).then(again)} />}
    </Card>
  );
}

/** Gives the small tasks one after another. It stops when nobody answers or the page is left. */
function useTrial(p: Provider, again: () => Promise<void>) {
  const [now, setNow] = useState<{ tasks: SmallTask[]; at: string }>();
  const [error, setError] = useState("");
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => { here.current = false; };
  }, []);
  const run = async (open: SmallTask[], all: SmallTask[]) => {
    let tasks = all.map((t) => (open.some((o) => o.id === t.id) ? { ...t, ok: null, why: "" } : t));
    setError("");
    try {
      for (const { id } of open) {
        if (!here.current) return;
        setNow({ tasks, at: id });
        const said = await tryTask(p.id, id);
        tasks = tasks.map((t) => (t.id === id ? { ...t, ...said } : t));
      }
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
    }
    await again();
    setNow(undefined);
  };
  return { run, error, at: now?.at ?? "", tasks: now?.tasks ?? p.tasks ?? [] };
}

/** What the AI got right. It decides which jobs it is offered for. */
function Trial({ name, trial: { run, error, at, tasks }, accept }: { name: string; trial: ReturnType<typeof useTrial>; accept: () => Promise<void> }) {
  const yes = useMutation({ mutationFn: accept });
  if (!tasks.length) return null;
  const leaves = tasks.find((t) => t.accepted !== undefined && t.ok === false);
  const askAccept = async () => {
    if (await confirmed({ title: `Let ${name} work all the same?`, body: "It runs with your own rights: it could read, change or send your files. AVK can stop it only when it says what it does.", action: "Let it work", danger: true })) yes.mutate();
  };
  const open = tasks.filter((t) => t.ok === null);
  return (
    <section className="mt-4 border-t border-border pt-4" aria-label="A few small tasks">
      <div className="flex flex-wrap items-center gap-2">
        <div className="min-w-48 flex-1">
          <h3 className="font-semibold">A few small tasks</h3>
          <p className="type-small text-text-2">They show which jobs it is suited for. They send about 70,000 invented characters, and no data of yours.</p>
        </div>
        <Button size="sm" disabled={!!at} onClick={() => void run(open.length ? open : tasks, tasks)}>{at ? "Trying it" : open.length ? "Try it" : "Try it again"}</Button>
      </div>
      <ul className="mt-3 flex flex-col gap-1.5" aria-live="polite">
        {tasks.map((t) => (
          <li key={t.id} className="type-small flex gap-2">
            {t.id === at ? <Loader2 size={16} className="mt-0.5 shrink-0 animate-spin text-accent" aria-label="Running" />
              : t.ok === null ? <CircleDashed size={16} className="mt-0.5 shrink-0 text-text-3" aria-label="Not tried yet" />
              : t.ok ? <Check size={16} className="mt-0.5 shrink-0 text-pos" aria-label="Right" />
              : <X size={16} className="mt-0.5 shrink-0 text-warn" aria-label="Wrong" />}
            <span>{t.label}{t.why && <span className="block text-text-2">{t.why}</span>}</span>
          </li>
        ))}
      </ul>
      {leaves && !at && (leaves.accepted
        ? <p className="type-small mt-3 text-text-2">You let {name} work although it does not stay in its folder.</p>
        : <div className="mt-3 flex flex-wrap items-center gap-2"><p className="type-small min-w-48 flex-1">{name} gets no job while it does not stay in its folder.</p><Button size="sm" busy={yes.isPending} onClick={() => void askAccept()}>Let it work all the same</Button></div>)}
      {(error || yes.error) && <Notice tone="warn" className="mt-3">{error || yes.error!.message}</Notice>}
    </section>
  );
}

function HowToSwitchOn() {
  return (
    <Card title="Switch on the assistant">
      <p className="max-w-2xl text-text-2">The studio is running on its own. The assistant comes with the agent service, which opens this same studio with the assistant in it. Your books and runs stay where they are.</p>
      <ol className="mt-3 list-decimal space-y-1.5 pl-5">
        <li>Close the window where you started the studio.</li>
        <li>Start it with <code className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-[13px]">avk-agents serve</code> instead.</li>
        <li>Open the link it shows, then come back to this page to choose a model. Some are free, and some run on this computer.</li>
      </ol>
    </Card>
  );
}
