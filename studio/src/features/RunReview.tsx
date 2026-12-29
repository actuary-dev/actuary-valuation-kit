import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Fingerprint, Play, RefreshCw, ShieldCheck } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
import { create } from "zustand";
import { approveScope, freezeScope, runScope, scopeKey, scopeStatus, short, usable, useRunScope, type RunScope, type ScopeBody } from "@/api/scopes";
import { Button, Dialog, Field, Input, Notice, Num, StatusChip } from "@/components/ui";
import { cn, fmtDate, fmtNumber, fmtSeconds, fmtTime, runTypeLabel } from "@/lib/format";
import { basisLabel, productLabel, summaryText } from "@/lib/labels";
import { stageLabel } from "@/lib/status";
import { changeText, settingText } from "@/lib/reserveSettings";
import { navigate } from "@/shell/router";
import { useConnection } from "@/store/connection";
import { saveAll } from "@/store/drafts";
import { toSetup, useDraft, useSaved, useStudio } from "@/store/studio";

/** Whether the review of the run being set up is open; any screen may open it. */
export const useReview = create<{ open: boolean; by: string; show: () => void; hide: () => void; setBy: (by: string) => void }>()((set) => ({
  open: false,
  by: "", // the name typed last, kept only while this page is open
  show: () => set({ open: true }),
  hide: () => set({ open: false }),
  setBy: (by) => set({ by }),
}));

const count = (n: number) => n.toLocaleString("en-GB");
const plural = (n: number, one: string, many = `${one}s`) => `${count(n)} ${n === 1 ? one : many}`;

/** Where the current setup stands: not checked, checked, approved, or changed since. */
export function ScopeState({ scope }: { scope: RunScope | null | undefined }) {
  const status = scopeStatus(scope, useSaved());
  return <StatusChip status={status} detail={status === "checked" || status === "approved" ? <span className="font-mono text-[11px]" title={`Scope ${scope?.digest}`}>{short(scope?.digest)}</span> : undefined} />;
}

/** The time to expect, stated with the run it is judged from, or that there is none. */
export function timeText(scope: RunScope): string {
  const t = scope.timing;
  if (!t) return "No completed run of this kind to judge the time from.";
  const span = t.low === t.high ? `About ${fmtSeconds(t.low)}` : `Between ${fmtSeconds(t.low)} and ${fmtSeconds(t.high)}`;
  return `${span}, judged from “${t.label}”: ${fmtSeconds(t.seconds)} for ${count(t.policy_months)} policy-months.`;
}

/** What is about to be valued, in one sentence. */
export function leadText(body: ScopeBody): string {
  const books = body.products.map((code) => plural(body.policies[code] ?? 0, `${productLabel(code)} policy`, `${productLabel(code)} policies`));
  const cases = body.cases.length > 1 ? `, with ${plural(body.cases.length, "case")}` : "";
  return `${runTypeLabel(body.run_type)} of ${books.join(", ")} at ${fmtDate(body.valuation_date)}${cases}.`;
}

/** The run's currency, or each one with what it belongs to; empty when none is stated. */
export function currencyText(body: ScopeBody): string {
  if (body.currency) return body.currency;
  const parts = Object.entries(body.currencies).map(([code, currency]) => [currency, productLabel(code)]);
  for (const [name, own] of Object.entries(body.case_inputs ?? {}))
    for (const [code, currency] of Object.entries(own.currencies ?? {}))
      if (currency !== body.currencies[code]) parts.push([currency, `${productLabel(code)} in ${name}`]);
  return parts.some(([currency]) => currency) ? parts.map(([currency, what]) => `${currency ?? "Not stated"} (${what})`).join(", ") : "";
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="type-caption text-text-2">{label}</dt>
      <dd className="font-medium break-words">{children}</dd>
    </div>
  );
}

export function ScopeFacts({ body, digest }: { body: ScopeBody; digest: string }) {
  const currency = currencyText(body);
  const own = Object.entries(body.case_inputs);
  const named = (names: string[]) => (names.length > 6 ? `${names.slice(0, 6).join(", ")} and ${names.length - 6} more` : names.join(", "));
  return (
    <div className="flex flex-col gap-4">
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-3">
        <Fact label="Run type">{runTypeLabel(body.run_type)}</Fact>
        <Fact label="Valuation date">{fmtDate(body.valuation_date)}</Fact>
        <Fact label="Projection term">{plural(body.projection_term, "year")}</Fact>
        <Fact label="Currency">{currency || <span className="text-warn">Not stated</span>}</Fact>
        <Fact label="Cases">{named(body.cases)}</Fact>
        <Fact label="Stresses">{body.stresses.length ? named(body.stresses) : "None"}</Fact>
        <Fact label="Outputs">{body.outputs.per_policy_month ? "With policy-month cashflows" : body.outputs.aggregate_only ? "Totals only" : "Totals and policies"}</Fact>
        <Fact label="Engine build">{body.build.build_id}</Fact>
        <Fact label="Scope">
          <span className="inline-flex items-center gap-1 font-mono text-[13px]" title={digest}>
            <Fingerprint size={13} aria-hidden="true" /> {short(digest)}
          </span>
        </Fact>
      </dl>
      <div className="overflow-x-auto rounded-lg border border-border">
      <table className="grid-table w-full">
        <thead>
          <tr>
            <th>Product</th>
            <th className="num">Policies</th>
            <th className="num">Economic paths</th>
            <th>Bases</th>
          </tr>
        </thead>
        <tbody>
          {body.products.map((code) => (
            <tr key={code}>
              <td className="font-medium">{productLabel(code)}</td>
              <td className="num"><Num value={body.policies[code] ?? 0} format={count} /></td>
              <td className="num"><Num value={body.paths[code]?.count ?? 0} format={count} /></td>
              <td>{(body.bases[code] ?? []).map(basisLabel).join(", ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {own.length > 0 && (
        <div>
          <h3 className="type-subhead mb-1">Cases with their own inputs</h3>
          <ul className="type-small list-disc pl-5">
            {own.map(([name, change]) => (
              <li key={name}>
                <span className="font-medium">{name}</span>{" "}
                <span className="text-text-2">
                  {Object.entries(change.policies).map(([code, n]) => `${plural(n, "policy", "policies")} of ${productLabel(code)}`).join(", ")}. Replaces {Object.keys(change.inputs).join(", ")}.
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** Check, read and approve the run being set up, then start exactly that run. */
export function RunReview() {
  const { open, hide } = useReview();
  return (
    <Dialog open={open} onOpenChange={(next) => !next && hide()} wide title="Review the run" description="Every setting and input is checked without projecting. What you approve here is exactly what runs.">
      {open && <Review />}
    </Dialog>
  );
}

function Review() {
  const { workspace, runFile, setOpenRun } = useStudio();
  const { by, setBy, hide } = useReview();
  const draft = useDraft();
  const online = useConnection((s) => s.state === "online");
  const client = useQueryClient();
  const current = useRunScope(workspace, runFile);
  const scope = current.data?.scope ?? null;
  const keep = (next: RunScope) => client.setQueryData(scopeKey(workspace, runFile), { scope: next });
  const setup = () => toSetup(workspace!, runFile!, draft);

  const check = useMutation({
    mutationFn: async () => {
      await saveAll(); // the studio compares later checks with the stored edits
      return freezeScope(setup());
    },
    onSuccess: keep,
  });
  const approved = usable(scope) ? scope.approval : null;
  const start = async (from: RunScope) => (await runScope(from.id, from.digest!, setup())).run;
  // "approve" records the approval; "both" goes on to start the run; "run" starts what is
  // already approved, so that the name and time of the approval stay as they were given.
  const act = useMutation({
    mutationFn: async (what: "approve" | "both" | "run") => {
      if (what === "run") return start(scope!);
      const next = await approveScope(scope!.id, scope!.digest!, by.trim(), setup());
      keep(next);
      return what === "both" ? start(next) : null;
    },
    onSuccess: (run) => {
      hide();
      if (!run) return;
      setOpenRun(run.id);
      void client.invalidateQueries({ queryKey: ["runs"] });
      navigate("results");
    },
    onError: () => void current.refetch(),
  });

  // Opening the review checks the run, unless a check of exactly this setup is at hand.
  const asked = useRef(false);
  const { mutate } = check;
  useEffect(() => {
    if (asked.current || !current.isFetchedAfterMount) return;
    asked.current = true;
    if (!usable(scope) && !(scope?.state === "checking" && !scope.stale.length)) mutate();
  }, [current.isFetchedAfterMount, scope, mutate]);

  // A refused approval says why the check is stale, which is shown below anyway.
  const problem = check.error ?? (scope?.stale.length ? null : act.error) ?? current.error;
  const waiting = check.isPending || !current.data || (scope?.state === "checking" && !check.error);
  const working = check.isPending || act.isPending;
  const checkAgain = () => {
    act.reset(); // a refusal of the earlier check says nothing about this one
    check.mutate();
  };
  const again = (
    <Button icon={<RefreshCw size={14} />} busy={check.isPending} disabled={!online || working} onClick={checkAgain}>
      Check again
    </Button>
  );
  if (waiting && !problem) return <Checking stage={scope?.stage ?? ""} />;
  const renamed = !approved || (!!by.trim() && by.trim() !== approved.by);
  return (
    <div className="flex flex-col gap-4">
      {problem && <Notice tone="error"><div role="alert">{settingText(problem.message)}</div></Notice>}
      {scope?.state === "failed" && (
        <Notice tone="error">
          <div role="alert">
            <strong className="block">The check did not pass. Correct what it names, then check again.</strong>
            <span className="break-words whitespace-pre-wrap">{settingText(scope.error)}</span>
          </div>
        </Notice>
      )}
      {scope?.state === "interrupted" && <Notice tone="warn">The studio stopped during this check. Check again to continue.</Notice>}
      {!!scope?.stale.length && (
        <Notice tone="warn">
          <div role="alert">{scope.stale.join(" ")}</div>
        </Notice>
      )}
      {scope?.scope && scope.digest && (
        <>
          <div>
            <p className="type-title text-pretty">{leadText(scope.scope)}</p>
            <p className="type-small mt-0.5 text-text-2">{timeText(scope)}</p>
          </div>
          {!currencyText(scope.scope) && <Notice tone="warn">The currency is not stated, so this run cannot be checked against another run’s currency. Set it in Run setup.</Notice>}
          <section>
            <h3 className="type-subhead mb-1">What you changed</h3>
            {scope.changes.length ? (
              <ul className="type-small list-disc pl-5">
                {scope.changes.map((c, i) => (
                  <li key={i}>
                    <span className="font-medium">{settingText(c.name)}</span>{" "}
                    <span className="break-words text-text-2">{changeText(c.name, c.detail, draft.settings)}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="type-small text-text-2">Nothing. {scope.run_file} runs as it is.</p>
            )}
          </section>
          <details className="group rounded-lg border border-border">
            <summary className="w-full px-3 py-2">Everything that was checked</summary>
            <div className="flex flex-col gap-4 border-t border-border p-3">
          <ScopeFacts body={scope.scope} digest={scope.digest} />
          <section>
            <h3 className="type-subhead mb-1">Checks</h3>
            <ul className="type-small list-disc pl-5 text-text-2">
              {[...scope.summaries, ...scope.notes].map((line) => <li key={line}>{settingText(summaryText(line))}</li>)}
            </ul>
          </section>
          {scope.work && (
            <section>
              <h3 className="type-subhead mb-1">Size</h3>
              <p className="type-small text-text-2">
                Up to {count(scope.work.policy_months)} policy-months: {plural(scope.work.policies, "policy", "policies")}, {plural(scope.work.months, "month")}, {plural(scope.work.projections, "projection")}.
                {scope.work.detail_rows > 0 && ` The cashflow files hold up to ${fmtNumber(scope.work.detail_rows)} rows.`}
              </p>
            </section>
          )}
            </div>
          </details>
        </>
      )}
      {scope?.approval && <Notice tone="ok">Approved{scope.approval.by ? ` by ${scope.approval.by}` : ""} on {fmtTime(scope.approval.at)}.</Notice>}
      <div className="flex flex-wrap items-start gap-x-3 gap-y-2 border-t border-border pt-4">
        {usable(scope) ? (
          <>
            <Field label={approved ? "Approve again as" : "Approved by"} hint="Optional here. A governed job needs a name." className="min-w-56 flex-1">
              <Input value={by} maxLength={120} autoComplete="name" disabled={working} onChange={(e) => setBy(e.target.value)} />
            </Field>
            <div className="flex flex-wrap gap-2 pt-5">
              {again}
              {renamed && (
                <Button icon={<ShieldCheck size={15} />} disabled={!online || working} busy={act.isPending && act.variables === "approve"} onClick={() => act.mutate("approve")}>
                  Approve only
                </Button>
              )}
              <Button variant="primary" icon={<Play size={15} />} disabled={!online || working} busy={act.isPending && act.variables !== "approve"} onClick={() => act.mutate(approved ? "run" : "both")}>
                {approved ? "Run as approved" : "Approve and run"}
              </Button>
            </div>
          </>
        ) : (
          <>
            {again}
            {(problem || scope?.state === "failed") && <Button onClick={() => { hide(); navigate("setup"); }}>Return to run setup</Button>}
          </>
        )}
      </div>
    </div>
  );
}

const CHECK_STAGES = ["queued", "starting", "validating"];

/** The check under way, with what it is doing now. */
function Checking({ stage }: { stage: string }) {
  const at = Math.max(0, CHECK_STAGES.indexOf(stage));
  return (
    <div className="px-2 py-10 text-center" role="status">
      <div className="mx-auto h-2 max-w-sm overflow-hidden rounded-full bg-surface-2">
        <div className={cn("progress-live h-full rounded-full bg-accent transition-[width] duration-500")} style={{ width: `${25 + 30 * at}%` }} />
      </div>
      <div className="type-subhead mt-4">Checking every setting and input</div>
      <div className="type-small text-text-2">{stage ? stageLabel(stage) : "Saving your changes first"}. Nothing is projected yet.</div>
    </div>
  );
}
