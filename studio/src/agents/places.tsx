/** Where the agent screens stand in the studio, and the links between them. */
import { type AnchorHTMLAttributes } from "react";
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

export const go = (page: Page, id = "") => navigate(...at(page, id));

export function Go({ page, id = "", ...rest }: AnchorHTMLAttributes<HTMLAnchorElement> & { page: Page; id?: string }) {
  return <a {...rest} href={addressOf(...at(page, id))} onClick={(event) => {
    if (event.metaKey || event.ctrlKey || event.button !== 0) return;
    event.preventDefault();
    go(page, id);
  }} />;
}
