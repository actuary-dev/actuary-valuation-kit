import { useEffect, useRef, useState } from "react";
import { useApi } from "@/api/provider";
import { browserSession, touchSession, usePreferences } from "@/state";
import { idleMs, type Draft } from "./session";

const empty: Draft = { text: "" };

/** The composer is keyed by thread and workspace. */
export function useDraft(thread: string | undefined) {
  const { workspace, identity } = useApi();
  const space = workspace ?? "";
  const user = identity.user;
  const slot = thread ?? "";
  const revision = usePreferences((state) => state.revision);
  const [draft, setDraft] = useState(() => browserSession.draft(space, user, slot) ?? empty);
  const [expires, setExpires] = useState(() => {
    const remaining = browserSession.remainingDraft(space, user, slot);
    return remaining ? Date.now() + remaining : 0;
  });
  const latest = useRef(draft);
  useEffect(() => {
    if (!expires) return;
    const timer = setTimeout(() => {
      browserSession.removeDraft(space, user, slot);
      latest.current = empty;
      setDraft(empty);
    }, Math.max(0, expires - Date.now()));
    return () => clearTimeout(timer);
  }, [expires, space, user, slot]);

  function edit(value: Draft) {
    latest.current = value;
    setDraft(value);
    browserSession.saveDraft(space, user, slot, value);
    touchSession();
    setExpires(Date.now() + idleMs);
  }

  function beginSubmit() {
    const value = latest.current;
    const storedWorkspace = browserSession.workspace();
    browserSession.removeDraft(space, user, slot);
    setExpires(0);
    const stillCurrent = () => usePreferences.getState().revision === revision &&
      browserSession.workspace() === storedWorkspace && latest.current === value &&
      !browserSession.draft(space, user, slot);
    return {
      accepted() {
        if (!stillCurrent()) return false;
        latest.current = empty;
        setDraft(empty);
        return true;
      },
      refused() {
        if (stillCurrent()) edit(value);
      },
    };
  }

  return { draft, edit, beginSubmit };
}
