import { useQueryClient } from "@tanstack/react-query";
import { CloudOff, FileWarning, KeyRound, LogOut, TabletSmartphone, type LucideIcon } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { useAssistantStatus } from "@/api/assistant";
import { request } from "@/api/client";
import { confirmed } from "@/components/confirm";
import { Button, Notice } from "@/components/ui";
import { useConnection } from "@/store/connection";
import { endSession, followDrafts, loadDraft, saveDraft, settle, useSession } from "@/store/drafts";
import { draftKey, useSaved, useStudio } from "@/store/studio";

const clock = (stamp: number) => new Date(stamp).toLocaleTimeString("en-GB");

/** Follows the drafts while the app is open and refreshes every screen after a reconnect. */
export function useDraftSync() {
  const client = useQueryClient();
  useEffect(() => followDrafts(() => void client.invalidateQueries()), [client]);
}

function Bar({ icon: Icon, children, actions }: { icon: LucideIcon; children: ReactNode; actions?: ReactNode }) {
  return (
    <Notice tone="warn">
      <div role="alert" className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Icon size={16} className="shrink-0" aria-hidden="true" />
        <span className="min-w-60 flex-1">{children}</span>
        {actions}
      </div>
    </Notice>
  );
}

/** Says when work on screen is not stored or not current, and what happens to it. */
export function SessionBar() {
  const { state, verified } = useConnection();
  const { ended, dismiss } = useSession();
  const saved = useSaved();
  const { workspace, runFile } = useStudio();
  // One action at a time: which one is under way, or why the last one failed.
  const [act, setAct] = useState<{ is: "idle" } | { is: "working"; on: string } | { is: "failed"; why: string }>({ is: "idle" });
  const key = draftKey(workspace, runFile);
  const start = (on: string, work: () => Promise<void>) => {
    setAct({ is: "working", on });
    work().then(() => setAct({ is: "idle" }), (error: Error) => setAct({ is: "failed", why: error.message }));
  };
  const button = (label: string, work: () => Promise<void>) => (
    <Button size="sm" busy={act.is === "working" && act.on === label} disabled={act.is === "working" || state !== "online"} onClick={() => start(label, work)}>
      {label}
    </Button>
  );
  return (
    <div className="flex shrink-0 flex-col gap-2 px-4 lg:px-6 [&>*]:mt-3">
      {state === "offline" && (
        <Bar icon={CloudOff}>
          <strong>The studio is not answering. Reconnecting…</strong> {verified ? `Figures on screen are from ${clock(verified)}, when it last answered.` : "It has not answered yet."} Your changes stay on this page and are saved when it answers again. Keep this tab open.
        </Bar>
      )}
      {ended && (
        <Bar icon={LogOut} actions={<Button size="sm" onClick={dismiss}>Continue</Button>}>
          {ended}
        </Bar>
      )}
      {saved?.state === "conflict" && (
        <Bar icon={TabletSmartphone} actions={<>{button("Load the other tab’s", () => settle(key, "theirs"))}{button("Keep these", () => settle(key, "mine"))}</>}>
          The changes to {runFile} were also edited in another tab. Nothing more is saved here until you choose one.{act.is === "failed" && ` ${act.why}`}
        </Bar>
      )}
      {saved?.state === "refused" && (
        <Bar icon={FileWarning} actions={button("Save again", () => saveDraft(key))}>
          <strong>Your changes to {runFile} are not saved.</strong> {saved.problem} They stay on this page while it is open.
        </Bar>
      )}
      {saved?.state === "unread" && (
        <Bar icon={FileWarning} actions={button("Read them again", () => loadDraft(key))}>
          <strong>Your stored changes to {runFile} could not be read.</strong> {saved.problem} Editing starts once they are read, so that nothing is replaced.
        </Bar>
      )}
    </div>
  );
}

const SAVED_LABEL = { loading: "Loading changes…", unread: "Changes not read", saved: "Saved", unsaved: "Saving soon…", saving: "Saving…", refused: "Not saved", conflict: "Not saved" };

/** One quiet word on whether the studio holds the changes on screen. */
export function SaveState() {
  const saved = useSaved();
  const offline = useConnection((s) => s.state === "offline");
  if (!saved) return null;
  const waiting = offline && (saved.state === "unsaved" || saved.state === "saving");
  return (
    <span role="status" className="type-caption font-normal text-text-2">
      {waiting ? "Will be saved on reconnect" : SAVED_LABEL[saved.state]}
    </span>
  );
}

export function EndSession() {
  const online = useConnection((s) => s.state === "online");
  const agents = !!useAssistantStatus();
  const client = useQueryClient();
  const [state, setState] = useState<{ is: "open" } | { is: "ending" } | { is: "failed"; why: string }>({ is: "open" });
  const end = async () => {
    const yes = await confirmed({ title: "End this session?", body: "Every change you have not run is removed. Finished runs stay.", action: "End session", danger: true });
    if (!yes) return;
    setState({ is: "ending" });
    const forget = agents ? request("/api/agents/identity", { method: "DELETE" }) : Promise.resolve();
    forget.then(endSession).then(() => {
      void client.resetQueries({ predicate: (query) => String(query.queryKey[0]).startsWith("agents") });
      setState({ is: "open" });
    }).catch((error: Error) => setState({ is: "failed", why: error.message }));
  };
  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        className="mt-2 -ml-2 text-rail-text hover:bg-rail-2 hover:text-white"
        icon={<LogOut size={13} />}
        title="Remove every change you have not run, as when leaving a shared computer"
        disabled={!online}
        busy={state.is === "ending"}
        onClick={() => void end()}
      >
        End session
      </Button>
      {state.is === "failed" && <div role="alert" className="mt-1 text-[#ffb4a8]">{state.why}</div>}
    </>
  );
}

/** Shown when this browser has not opened the link the studio printed. */
export function Locked() {
  return (
    <main className="paper grid h-full place-items-center p-6">
      <div className="max-w-lg rounded-2xl border border-border bg-surface p-8 shadow-[var(--shadow-2)]">
        <KeyRound size={28} className="text-accent" aria-hidden="true" />
        <h1 className="type-display mt-3">Open the studio from its link</h1>
        <p className="mt-2 text-text-2">Other accounts on this computer can reach this address, so the studio answers only a browser that opened the link it printed when it started.</p>
        <ol className="mt-4 list-decimal space-y-1 pl-5">
          <li>Go to the window where you started the studio.</li>
          <li>Open the link it shows. It ends with #key= and a long code.</li>
        </ol>
        <p className="type-small mt-4 text-text-2">This page opens by itself once you have. If that window is closed, start the studio again the same way. Your runs and unsaved changes are kept.</p>
      </div>
    </main>
  );
}
