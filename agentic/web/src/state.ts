import { create } from "zustand";
import type { Identity } from "./api/types";
import { createSession, idleMs } from "./lib/session";

export const browserSession = createSession({
  get length() { return window.sessionStorage.length; },
  key: (index) => window.sessionStorage.key(index),
  getItem: (key) => window.sessionStorage.getItem(key),
  setItem: (key, value) => window.sessionStorage.setItem(key, value),
  removeItem: (key) => window.sessionStorage.removeItem(key),
});

const themeKey = "avk-agent-console-preferences";
function loadTheme() {
  try {
    const old = JSON.parse(localStorage.getItem(themeKey) ?? "null")?.state;
    if (old?.identity) storeTheme(old.theme === "dark" ? "dark" : "light");
    return old?.theme === "dark" ? "dark" : "light";
  } catch { return "light"; }
}
function storeTheme(theme: "light" | "dark") {
  try { localStorage.setItem(themeKey, JSON.stringify({ state: { theme } })); } catch { /* Optional preference. */ }
}

interface Preferences {
  theme: "light" | "dark";
  identity: Identity;
  revision: number;
  signOutCount: number;
  /** Why the default identity is in use, until an identity is chosen or the notice is dismissed. */
  signedOut?: "user" | "idle";
  setTheme: (theme: Preferences["theme"]) => void;
  setIdentity: (identity: Identity) => void;
  signOut: (reason?: "user" | "idle") => void;
  dismissSignedOut: () => void;
}
const defaultIdentity: Identity = { user: "demo-actuary", role: "requester" };
browserSession.sweep();
let expiry: ReturnType<typeof setTimeout> | undefined;
function armExpiry(delay = idleMs) {
  clearTimeout(expiry);
  expiry = setTimeout(() => usePreferences.getState().signOut("idle"), delay);
}
export function touchSession() {
  browserSession.saveIdentity(usePreferences.getState().identity);
  armExpiry();
}

export const usePreferences = create<Preferences>((set) => ({
  theme: loadTheme(),
  identity: browserSession.identity() ?? defaultIdentity,
  revision: 0,
  signOutCount: 0,
  setTheme: (theme) => { storeTheme(theme); set({ theme }); },
  setIdentity: (identity) => {
    browserSession.clear();
    set((state) => ({ identity, signedOut: undefined, revision: state.revision + 1 }));
    touchSession();
  },
  dismissSignedOut: () => set({ signedOut: undefined }),
  signOut: (reason = "user") => {
    clearTimeout(expiry);
    browserSession.clear();
    set((state) => ({ identity: defaultIdentity, signedOut: reason, revision: state.revision + 1,
      signOutCount: state.signOutCount + 1 }));
  },
}));

const remaining = browserSession.remainingIdentity();
if (remaining) armExpiry(remaining);
