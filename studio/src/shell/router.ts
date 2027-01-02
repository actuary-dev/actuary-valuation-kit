import { useSyncExternalStore } from "react";
import { BarChart3, Blocks, Bot, FileCheck2, FileInput, FileSpreadsheet, Fingerprint, FolderOpen, GitCompare, House, Package, Settings2, SlidersHorizontal, Table2, UserCheck, Users, Workflow } from "lucide-react";

export const SCREENS = [
  { id: "home", path: "/", label: "Home", icon: House, group: "", step: 0, hint: "Ask a question or pick up where you left off" },
  { id: "workspace", path: "/workspaces", label: "Books", icon: FolderOpen, group: "Prepare", step: 1, hint: "Your books, their run files and recent runs" },
  { id: "setup", path: "/setup", label: "Run setup", icon: SlidersHorizontal, group: "Prepare", step: 2, hint: "Run type, dates, cases, stresses and IFRS 17" },
  { id: "product", path: "/product", label: "Product", icon: Package, group: "Prepare", step: 3, hint: "Parameters and product features" },
  { id: "assumptions", path: "/assumptions", label: "Assumptions", icon: Table2, group: "Prepare", step: 4, hint: "Tables, curves and factors" },
  { id: "policies", path: "/policies", label: "Policies", icon: Users, group: "Prepare", step: 5, hint: "Policy data and selections" },
  { id: "import", path: "/import", label: "Import policies", icon: FileInput, group: "Prepare", step: 0, hint: "Turn a policy extract into a reconciled book" },
  { id: "results", path: "/results", label: "Results", icon: BarChart3, group: "Review", step: 0, hint: "What each run found, and where it comes from" },
  { id: "compare", path: "/compare", label: "Compare", icon: GitCompare, group: "Review", step: 0, hint: "Two runs side by side" },
  { id: "audit", path: "/audit", label: "Audit workbook", icon: FileSpreadsheet, group: "Review", step: 0, hint: "Formula workbooks that reconcile with AVK" },
  { id: "packs", path: "/review-pack", label: "Review pack", icon: FileCheck2, group: "Review", step: 0, hint: "Hand a finished run to a reviewer" },
  { id: "builds", path: "/builds", label: "New products", icon: Blocks, group: "Extend", step: 0, hint: "Describe a product and have it built and checked" },
  { id: "operations", path: "/operations", label: "Operations", icon: Workflow, group: "Extend", step: 0, hint: "Governed jobs, compare, trace and approvals" },
  { id: "ask", path: "/ask", label: "Ask with evidence", icon: Fingerprint, group: "Agents", step: 0, hint: "Questions answered with figures you can trace, checked before you see them" },
  { id: "answers", path: "/review-answers", label: "Review answers", icon: UserCheck, group: "Agents", step: 0, hint: "Read and sign off the answers that others asked for" },
  { id: "tuning", path: "/tuning", label: "Tuning", icon: Settings2, group: "Agents", step: 0, hint: "What the agents are set to, and a way to try another value" },
  { id: "ai", path: "/ai", label: "AI settings", icon: Bot, group: "Extend", step: 0, hint: "Choose the model that answers your questions" },
] as const;

export const GROUPS = ["", "Prepare", "Review", "Agents", "Extend"] as const;

/** The screens a newcomer needs. The others are one press away, under "All screens". */
export const PLAIN: readonly string[] = ["home", "results", "compare", "assumptions", "import"];

/** The screens of the agents. They show only where the studio runs with the agent service. */
export const isAgentic = (screen: { group: string }) => screen.group === "Agents";

export type ScreenId = (typeof SCREENS)[number]["id"];
export const titleOf = (id: ScreenId) => SCREENS.find((s) => s.id === id)!.label;
export const isScreen = (id: string): id is ScreenId => SCREENS.some((s) => s.id === id);

const listeners = new Set<() => void>();
window.addEventListener("popstate", () => listeners.forEach((l) => l()));

export function currentScreen(): ScreenId {
  const path = window.location.pathname.replace(/\/+$/, "") || "/";
  return SCREENS.find((s) => s.path === path)?.id ?? "home";
}

/** The address of a screen, with what it has open, such as one question. */
export const addressOf = (id: ScreenId, open: Record<string, string> = {}) => {
  const query = new URLSearchParams(open).toString();
  return SCREENS.find((s) => s.id === id)!.path + (query && `?${query}`);
};

export function navigate(id: ScreenId, open?: Record<string, string>) {
  const address = addressOf(id, open);
  if (currentScreen() === id && (!open || address === window.location.pathname + window.location.search)) return;
  window.history.pushState(null, "", address);
  listeners.forEach((l) => l());
  document.querySelector("main")?.scrollTo({ top: 0 });
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};
export const useScreen = (): ScreenId => useSyncExternalStore(subscribe, currentScreen);
/** What the address says the screen has open under this name, or null. */
export const useOpen = (name: string) => useSyncExternalStore(subscribe, () => new URLSearchParams(window.location.search).get(name));
