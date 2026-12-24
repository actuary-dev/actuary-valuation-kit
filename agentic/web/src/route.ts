import { useSyncExternalStore } from "react";

export const pages = ["ask", "explore", "approvals", "review", "audit", "records", "tuning", "runs", "measures", "jobs", "methodology", "capabilities", "about"] as const;
export type Page = typeof pages[number];
function subscribe(callback: () => void) {
  window.addEventListener("hashchange", callback);
  return () => window.removeEventListener("hashchange", callback);
}
const snapshot = () => window.location.hash;

export function href(page: Page, id?: string) {
  return `#/${page}${id ? `/${encodeURIComponent(id)}` : ""}`;
}
export function go(page: Page, id?: string) {
  window.location.hash = href(page, id);
}
export function useRoute() {
  const hash = useSyncExternalStore(subscribe, snapshot);
  const [, key, encoded] = hash.split("/");
  const page = pages.find((name) => name === key) ?? "ask";
  let id: string | undefined;
  try { if (encoded) id = decodeURIComponent(encoded); } catch { id = undefined; }
  return { page, id };
}
