/** Where the agent screens stand in the studio, and the links between them. */
import { type AnchorHTMLAttributes } from "react";
import { Button } from "@/components/ui";
import { addressOf, navigate, type ScreenId } from "@/shell/router";

export type Page = "ask" | "records" | "approvals" | "review" | "explore" | "tuning";
/** Each page: its screen, and the name in the address of what it has open. */
const PLACES: Record<Page, [ScreenId, string]> = {
  ask: ["ask", "thread"],
  records: ["ask", "answer"],
  approvals: ["operations", "decision"],
  review: ["answers", "answer"],
  explore: ["results", "explore"],
  tuning: ["tuning", "experiment"],
};
const at = (page: Page, id: string): [ScreenId, Record<string, string>] => [PLACES[page][0], { [PLACES[page][1]]: id }];

export const screenOf = (page: Page) => PLACES[page][0];
export const go = (page: Page, id = "") => navigate(...at(page, id));

/** The agents once had a page of their own, the Agent Console, whose addresses look like
 * `/console/#/review/id`. A saved one opens the same thing in the studio. */
const CONSOLE: Record<string, string> = {
  runs: "/results", measures: "/results", jobs: "/operations?decision=", capabilities: "/product", about: "/",
};
const plain = (text: string) => { try { return decodeURIComponent(text); } catch { return text; } };
export function fromConsole({ pathname, hash }: { pathname: string; hash: string }): string | null {
  const old = /^#\/([a-z]+)(?:\/([^/?]+))?/.exec(hash);
  if (!old && !/^\/console\/?$/.test(pathname)) return null;
  const [, page = "ask", id = ""] = old ?? [];
  return CONSOLE[page] ?? addressOf(...at(page in PLACES ? page as Page : "ask", plain(id)));
}

/** Whether the agents run without the rest of the studio, as on a shared server. */
export const alone = () => document.documentElement.dataset.only === "agents";

/** The one button that helps where nothing can be shown: a screen of the studio, or a question where the agents run alone. */
export function ToStudio({ screen, children }: { screen: ScreenId; children: string }) {
  return alone() ? <AskFirst /> : <Button variant="primary" onClick={() => navigate(screen)}>{children}</Button>;
}
export const AskFirst = () => <Button variant="primary" onClick={() => go("ask", "new")}>Ask a question</Button>;

export function Go({ page, id = "", ...rest }: AnchorHTMLAttributes<HTMLAnchorElement> & { page: Page; id?: string }) {
  return <a {...rest} href={addressOf(...at(page, id))} onClick={(event) => {
    if (event.metaKey || event.ctrlKey || event.button !== 0) return;
    event.preventDefault();
    go(page, id);
  }} />;
}
