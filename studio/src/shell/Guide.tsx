import { ArrowRight, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useRuns } from "@/api/client";
import { Button } from "@/components/ui";
import { active } from "@/lib/status";
import { navigate, useScreen, type ScreenId } from "./router";

/** The way of a newcomer from nothing to an own list: what is on the page, and one thing to press. */
const WAY: { on: ScreenId; see: string; press?: string; to?: ScreenId; button?: string }[] = [
  { on: "home", see: "A book is a list of policies with the assumptions that value it.", press: "Press “Value a demo book”. Its result opens by itself." },
  { on: "results", see: "The large figure is the value of the whole book.", press: "Press one of the ideas beside it to see what moves it." },
  { on: "results", see: "The large figure is the value of the whole book. Beside it is what one change does to it.", to: "compare", button: "Compare the two runs" },
  { on: "compare", see: "A is the earlier run and B the later one. Every difference is B less A.", to: "audit", button: "See it calculated in Excel" },
  { on: "audit", see: "“Make the workbook” writes every formula for a few policies and checks it against the run.", to: "import", button: "Value my own policies" },
];
const KEPT = "avk-studio-first-steps";
const GONE = -1;

/** One line above the page during the first steps. It covers nothing, and once closed it never returns. */
export function Guide() {
  const screen = useScreen();
  const runs = useRuns().data?.runs;
  const [at, setAt] = useState<number | null>(() => {
    const kept = localStorage.getItem(KEPT);
    return kept === null ? null : Number(kept);
  });
  const move = (to: number) => {
    localStorage.setItem(KEPT, String(to));
    setAt(to);
  };
  const done = runs?.filter((r) => r.status === "completed").length;
  useEffect(() => {
    if (done === undefined || at === GONE) return;
    // Whoever has more than the two runs of a prepared demo already knows the way.
    if (at === null) return move(done > 2 ? GONE : 0);
    const reached = Math.max(at, Math.min(done, 2), done > 1 && screen === "compare" ? 3 : 0, done && screen === "audit" ? 4 : 0);
    if (reached !== at) move(reached);
  }, [at, done, screen]);

  const step = at === null ? undefined : WAY[at];
  const here = step?.on === screen;
  if (!step || (!here && screen !== "home") || runs?.some((r) => active(r.status))) return null;
  const close = () => {
    move(GONE);
    document.querySelector("main")?.focus();
  };
  const go = () => {
    if (here && at === WAY.length - 1) move(GONE);
    navigate(here ? step.to! : step.on);
  };
  return (
    <aside aria-label="First steps" className="mx-auto mb-4 flex max-w-[1680px] items-center gap-3 rounded-xl border border-accent/30 bg-accent-soft py-2 pr-2 pl-4">
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1.5">
        <span className="type-caption text-accent-text">First steps</span>
        <p className="min-w-0 flex-1 basis-60">{here ? <>{step.see}{step.press && <> <span className="font-medium">{step.press}</span></>}</> : "Your first steps go on where you left them."}</p>
        {(!here || step.to) && <Button size="sm" icon={<ArrowRight size={14} />} onClick={go}>{here ? step.button : "Carry on"}</Button>}
      </div>
      <Button size="sm" variant="ghost" aria-label="Close the first steps for good" title="Close for good" icon={<X size={16} />} onClick={close} />
    </aside>
  );
}
